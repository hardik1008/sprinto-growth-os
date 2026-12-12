"""Background jobs (Celery + Redis, ADR-0004).

Run a worker with:  celery -A app.jobs worker --loglevel=INFO --concurrency=2
"""

from __future__ import annotations

import logging
import uuid

from celery import Celery
from kombu.exceptions import OperationalError

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.integrations.runtime import get_llm, get_search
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
    finally:
        db.close()


def enqueue_research(run_id: uuid.UUID) -> None:
    try:
        research_company_task.apply_async(args=[str(run_id)], retry=False)
    except OperationalError as exc:
        raise JobQueueUnavailable(str(exc)) from exc


def queued_or_running(status: RunStatus) -> bool:
    return status in (RunStatus.queued, RunStatus.running)
