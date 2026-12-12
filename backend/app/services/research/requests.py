"""Queueing research runs (used by the companies and campaigns routers)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.models import AgentRun, Company, CompanyStatus, IcpAssessment, RunStatus
from app.services.audit import RequestContext, RunRecorder, record_audit
from app.services.research.pipeline import AGENT


class QueueUnavailable(Exception):
    pass


def active_run(db: Session, company: Company) -> AgentRun | None:
    return db.scalar(select(AgentRun).where(
        AgentRun.subject_type == "company", AgentRun.subject_id == company.id, AgentRun.agent == AGENT,
        AgentRun.status.in_([RunStatus.queued, RunStatus.running]),
    ).order_by(AgentRun.created_at.desc()).limit(1))


def queue_research(db: Session, *, company: Company, user_id: uuid.UUID, ctx: RequestContext | None,
                   campaign_id: uuid.UUID | None = None) -> tuple[AgentRun, bool]:
    """Create a queued run and hand it to the worker. Returns (run, created)."""
    from app.jobs import JobQueueUnavailable, enqueue_research  # local import: jobs imports the pipeline

    existing = active_run(db, company)
    if existing:
        return existing, False
    run = AgentRun(workspace_id=company.workspace_id, agent=AGENT, subject_type="company", subject_id=company.id,
                   status=RunStatus.queued, triggered_by=user_id,
                   input={"domain": company.domain, "campaign_id": str(campaign_id) if campaign_id else None})
    db.add(run)
    db.flush()
    rec = RunRecorder(db, run)
    rec.event("queued", f"Research queued for {company.domain}")
    record_audit(db, workspace_id=company.workspace_id, actor_user_id=user_id, action="company.research_requested",
                 entity_type="company", entity_id=company.id, after={"run_id": str(run.id)}, ctx=ctx)
    db.commit()
    try:
        enqueue_research(run.id)
    except JobQueueUnavailable as exc:
        db.refresh(run)
        rec = RunRecorder.resume(db, run)
        rec.fail("The job queue (Redis) is unavailable, so research could not start.")
        if company.status == CompanyStatus.pending:
            pass  # untouched: nothing was attempted
        db.commit()
        raise QueueUnavailable(str(exc)) from exc
    db.refresh(run)
    return run, True


def latest_assessments(db: Session, company_ids: list[uuid.UUID]) -> dict[uuid.UUID, IcpAssessment]:
    if not company_ids:
        return {}
    rows = db.scalars(
        select(IcpAssessment)
        .where(IcpAssessment.company_id.in_(company_ids))
        .ext(distinct_on(IcpAssessment.company_id))
        .order_by(IcpAssessment.company_id, IcpAssessment.version.desc())
    ).all()
    return {r.company_id: r for r in rows}


def assessment_summary(a: IcpAssessment | None) -> dict | None:
    if a is None:
        return None
    return {"score": float(a.total_score), "decision": a.decision, "coverage": float(a.coverage),
            "version": a.version, "created_at": a.created_at, "flags": a.flags}
