"""Background jobs (Celery + Redis, ADR-0004).

Run a worker with:  celery -A app.jobs worker --loglevel=INFO --concurrency=2
Run the scheduler:  celery -A app.jobs beat --loglevel=INFO   (mailbox sync and follow-ups, from Milestone 5)
"""

from __future__ import annotations

import logging
import uuid

from celery import Celery
from kombu.exceptions import OperationalError
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.integrations.runtime import (
    get_email_finders,
    get_email_verifier,
    get_llm,
    get_search,
)
from app.models import AgentRun, Company, CompanyStatus, RunStatus
from app.services.audit import RunRecorder
from app.services.research.fetcher import Fetcher
from app.services.research.pipeline import ResearchDeps, run_company_research

log = logging.getLogger("sgos.jobs")
_settings = get_settings()

celery_app = Celery("sgos", broker=_settings.redis_url)
celery_app.conf.update(
    task_always_eager=_settings.jobs_eager,
    task_eager_propagates=False,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=15 * 60,
    task_time_limit=16 * 60,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"max_retries": 1},
)


class JobQueueUnavailable(Exception):
    pass


@celery_app.task(name="research.company")
def research_company_task(run_id: str) -> None:
    db = get_sessionmaker()()
    try:
        run = db.get(AgentRun, uuid.UUID(run_id))
        if run is None:
            return
        llm = get_llm(db, run.workspace_id)
        if llm is None:
            rec = RunRecorder.resume(db, run)
            rec.fail("No language model is connected. Configure one on the Integrations page.")
            company = db.get(Company, run.subject_id)
            if company:
                company.status = CompanyStatus.research_failed
            db.commit()
            return
        with Fetcher() as fetcher:
            run_company_research(db, run.id, ResearchDeps(llm=llm, search=get_search(db, run.workspace_id),
                                                          fetcher=fetcher))
        _chain_people(db, run.id)
    finally:
        db.close()


def _chain_people(db, run_id: uuid.UUID) -> None:
    """Qualified and needs-review companies go straight on to decision-maker discovery (Agent 6)."""
    from app.models import IcpAssessment
    from app.services.research.requests import QueueUnavailable, queue_people

    if not get_settings().auto_discover_contacts:
        return
    db.expire_all()
    a = db.scalar(select(IcpAssessment).where(IcpAssessment.run_id == run_id))
    if a is None or a.decision.value not in ("qualified", "needs_review"):
        return
    company = db.get(Company, a.company_id)
    try:
        queue_people(db, company=company, user_id=None, ctx=None, parent_run_id=run_id)
    except QueueUnavailable:
        log.warning("could not chain contact discovery for %s", company.domain)


@celery_app.task(name="people.discover")
def discover_people_task(run_id: str) -> None:
    from app.services.people.discovery import PeopleDeps, run_people_discovery

    db = get_sessionmaker()()
    try:
        run = db.get(AgentRun, uuid.UUID(run_id))
        if run is None:
            return
        llm = get_llm(db, run.workspace_id)
        if llm is None:
            RunRecorder.resume(db, run).fail("No language model is connected. Configure one on the Integrations page.")
            db.commit()
            return
        with Fetcher() as fetcher:
            run_people_discovery(db, run.id, PeopleDeps(
                llm=llm, search=get_search(db, run.workspace_id), fetcher=fetcher,
                email_finders=get_email_finders(db, run.workspace_id),
                email_verifier=get_email_verifier(db, run.workspace_id)))
    finally:
        db.close()


def enqueue_people(run_id: uuid.UUID) -> None:
    try:
        discover_people_task.apply_async(args=[str(run_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


@celery_app.task(name="drafting.generate")
def draft_task(run_id: str) -> None:
    from app.services.drafting.agent import run_drafting

    db = get_sessionmaker()()
    try:
        run = db.get(AgentRun, uuid.UUID(run_id))
        if run is None:
            return
        llm = get_llm(db, run.workspace_id)
        if llm is None:
            RunRecorder.resume(db, run).fail("No language model is connected. Configure one on the Integrations page.")
            db.commit()
            return
        run_drafting(db, run.id, llm)  # active learning rules are loaded (and recorded) by the drafting agent
    finally:
        db.close()


def enqueue_draft(run_id: uuid.UUID) -> None:
    try:
        draft_task.apply_async(args=[str(run_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


def enqueue_research(run_id: uuid.UUID) -> None:
    try:
        research_company_task.apply_async(args=[str(run_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


def queued_or_running(status: RunStatus) -> bool:
    return status in (RunStatus.queued, RunStatus.running)


# ---------------------------------------------------------------- mailbox and follow-ups (M5)
celery_app.conf.beat_schedule = {
    "mail-sync-all": {"task": "mail.sync_all", "schedule": float(_settings.mail_sync_seconds)},
    "followups-tick-all": {"task": "followups.tick_all", "schedule": float(_settings.followup_tick_seconds)},
}


def _google_workspaces(db) -> list[uuid.UUID]:
    from app.models import Integration, IntegrationStatus

    return list(db.scalars(select(Integration.workspace_id).where(
        Integration.provider == "google", Integration.status.in_((IntegrationStatus.connected,
                                                                  IntegrationStatus.configured)))))


@celery_app.task(name="mail.sync")
def mail_sync_task(workspace_id: str) -> dict:
    from app.integrations.runtime import get_google
    from app.services.outreach.sync import sync_workspace

    db = get_sessionmaker()()
    try:
        ws_id = uuid.UUID(workspace_id)
        mailer = get_google(db, ws_id)
        if mailer is None:
            return {"skipped": "no mailbox"}
        stats = sync_workspace(db, ws_id, mailer, get_llm(db, ws_id))
        _record_sync(db, ws_id, stats)
        return stats.__dict__
    finally:
        db.close()


def _record_sync(db, ws_id, stats) -> None:
    from datetime import UTC, datetime

    from app.models import Workspace

    ws = db.get(Workspace, ws_id)
    ws.settings = {**(ws.settings or {}), "mailbox_sync": {
        "at": datetime.now(UTC).isoformat(), "threads": stats.threads, "inbound": stats.inbound,
        "bounces": stats.bounces, "reconciled": stats.reconciled, "errors": stats.errors[:5]}}
    db.commit()


@celery_app.task(name="mail.sync_all")
def mail_sync_all_task() -> None:
    db = get_sessionmaker()()
    try:
        for ws_id in _google_workspaces(db):
            mail_sync_task.delay(str(ws_id))
    finally:
        db.close()


@celery_app.task(name="followups.tick")
def followups_tick_task(workspace_id: str) -> dict:
    from app.services.outreach.followups import tick

    db = get_sessionmaker()()
    try:
        ws_id = uuid.UUID(workspace_id)
        return tick(db, ws_id, get_llm(db, ws_id)).__dict__
    finally:
        db.close()


@celery_app.task(name="followups.tick_all")
def followups_tick_all_task() -> None:
    from app.models import FollowUpStatus, FollowUpTask

    db = get_sessionmaker()()
    try:
        for ws_id in set(db.scalars(select(FollowUpTask.workspace_id).where(
                FollowUpTask.status == FollowUpStatus.scheduled))):
            followups_tick_task.delay(str(ws_id))
    finally:
        db.close()


def enqueue_mail_sync(workspace_id: uuid.UUID) -> None:
    try:
        mail_sync_task.apply_async(args=[str(workspace_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


# ---------------------------------------------------------------- CRM outbox (M6)
celery_app.conf.beat_schedule["crm-flush-all"] = {"task": "crm.flush_all", "schedule": 120.0}


@celery_app.task(name="crm.flush")
def crm_flush_task(workspace_id: str) -> dict:
    from app.integrations.runtime import get_crm
    from app.services.crm.sync import flush

    db = get_sessionmaker()()
    try:
        ws_id = uuid.UUID(workspace_id)
        crm = get_crm(db, ws_id)
        if crm is None:
            return {"skipped": "no CRM connected"}
        return flush(db, ws_id, crm).__dict__
    finally:
        db.close()


@celery_app.task(name="crm.flush_all")
def crm_flush_all_task() -> None:
    from app.models import CrmEvent, CrmEventStatus

    db = get_sessionmaker()()
    try:
        for ws_id in set(db.scalars(select(CrmEvent.workspace_id).where(CrmEvent.status == CrmEventStatus.pending))):
            crm_flush_task.delay(str(ws_id))
    finally:
        db.close()


def enqueue_crm_flush(workspace_id: uuid.UUID) -> None:
    try:
        crm_flush_task.apply_async(args=[str(workspace_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


celery_app.conf.beat_schedule["retention-purge"] = {"task": "retention.purge", "schedule": 24 * 3600.0}


@celery_app.task(name="retention.purge")
def retention_purge_task() -> dict:
    from app.services.retention import purge

    db = get_sessionmaker()()
    try:
        return purge(db).__dict__
    finally:
        db.close()
