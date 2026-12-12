"""Audit trail, agent-run timelines and the Command Centre summary — all read from real records."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import DB, Member
from app.integrations.registry import PROVIDERS
from app.models import (
    AgentRun,
    AuditLog,
    Campaign,
    CampaignStatus,
    Company,
    Integration,
    IntegrationStatus,
    Suppression,
    UsageRecord,
    User,
)

router = APIRouter(tags=["activity"])


def _audit_dict(a: AuditLog, actor: User | None) -> dict:
    return {
        "id": str(a.id),
        "created_at": a.created_at,
        "actor_type": a.actor_type,
        "actor": {"id": str(actor.id), "full_name": actor.full_name, "email": actor.email} if actor else None,
        "action": a.action,
        "entity_type": a.entity_type,
        "entity_id": str(a.entity_id) if a.entity_id else None,
        "before": a.before,
        "after": a.after,
        "ip": a.ip,
    }


@router.get("/audit")
def list_audit(
    member: Member,
    db: DB,
    action: str | None = Query(default=None, max_length=100),
    entity_type: str | None = Query(default=None, max_length=64),
    entity_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    before: datetime | None = None,
) -> dict:
    stmt = (
        select(AuditLog, User)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.workspace_id == member.workspace_id)
    )
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if before:
        stmt = stmt.where(AuditLog.created_at < before)
    rows = db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit + 1)).all()
    items = [_audit_dict(a, u) for a, u in rows[:limit]]
    return {"items": items, "next_before": items[-1]["created_at"] if len(rows) > limit else None}


@router.get("/runs")
def list_runs(member: Member, db: DB, limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
    runs = db.scalars(
        select(AgentRun).where(AgentRun.workspace_id == member.workspace_id).order_by(AgentRun.created_at.desc()).limit(limit)
    ).all()
    return [
        {"id": str(r.id), "agent": r.agent, "status": r.status, "subject_type": r.subject_type,
         "subject_id": str(r.subject_id) if r.subject_id else None, "started_at": r.started_at,
         "finished_at": r.finished_at, "error": r.error, "output": r.output}
        for r in runs
    ]


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, member: Member, db: DB) -> dict:
    r = db.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.workspace_id == member.workspace_id))
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    return {
        "id": str(r.id), "agent": r.agent, "status": r.status, "subject_type": r.subject_type,
        "subject_id": str(r.subject_id) if r.subject_id else None, "input": r.input, "output": r.output,
        "error": r.error, "started_at": r.started_at, "finished_at": r.finished_at,
        "events": [{"seq": e.seq, "type": e.type, "message": e.message, "payload": e.payload,
                    "created_at": e.created_at} for e in r.events],
    }


@router.get("/dashboard")
def dashboard(member: Member, db: DB) -> dict:
    ws = member.workspace_id
    company_by_status = dict(
        db.execute(select(Company.status, func.count()).where(Company.workspace_id == ws).group_by(Company.status)).all()
    )
    campaigns_by_status = dict(
        db.execute(select(Campaign.status, func.count()).where(Campaign.workspace_id == ws).group_by(Campaign.status)).all()
    )
    integrations = {r.provider: r.status for r in db.scalars(select(Integration).where(Integration.workspace_id == ws))}
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    usage = db.execute(
        select(UsageRecord.provider, func.count(), func.sum(UsageRecord.cost_usd))
        .where(UsageRecord.workspace_id == ws, UsageRecord.created_at >= month_start)
        .group_by(UsageRecord.provider)
    ).all()
    recent = db.execute(
        select(AuditLog, User).outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.workspace_id == ws).order_by(AuditLog.created_at.desc()).limit(8)
    ).all()
    week_ago = datetime.now(UTC) - timedelta(days=7)
    return {
        "companies": {
            "total": sum(company_by_status.values()),
            "added_last_7_days": db.scalar(
                select(func.count()).select_from(Company).where(Company.workspace_id == ws, Company.created_at >= week_ago)
            ),
            "by_status": {k.value: v for k, v in company_by_status.items()},
        },
        "campaigns": {
            "total": sum(campaigns_by_status.values()),
            "active": campaigns_by_status.get(CampaignStatus.active, 0),
            "by_status": {k.value: v for k, v in campaigns_by_status.items()},
        },
        "suppressions": db.scalar(select(func.count()).select_from(Suppression).where(Suppression.workspace_id == ws)),
        "integrations": [
            {"key": k, "name": d.name, "capabilities": [c.value for c in d.capabilities],
             "available": d.health_check is not None,
             "status": integrations.get(k, IntegrationStatus.not_configured)}
            for k, d in PROVIDERS.items()
        ],
        "usage_this_month": [
            {"provider": p, "calls": n, "cost_usd": float(c) if c is not None else None} for p, n, c in usage
        ],
        "recent_activity": [_audit_dict(a, u) for a, u in recent],
    }


@router.get("/analytics")
def analytics(member: Member, db: DB, days: int = Query(90, ge=7, le=365)) -> dict:
    from app.services.analytics import compute

    return compute(db, member.workspace_id, days)
