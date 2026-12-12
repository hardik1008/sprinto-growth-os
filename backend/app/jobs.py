"""Background jobs (Celery + Redis, ADR-0004).

Run a worker with:  celery -A app.jobs worker --loglevel=INFO --concurrency=2
"""

from __future__ import annotations

import logging
import uuid

from celery import Celery
from sqlalchemy import select
from kombu.exceptions import OperationalError

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.integrations.runtime import get_email_finders, get_email_verifier, get_llm, get_search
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
    from app.services.learning import active_rule_texts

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
        run_drafting(db, run.id, llm, rules=active_rule_texts(db, run.workspace_id))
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
