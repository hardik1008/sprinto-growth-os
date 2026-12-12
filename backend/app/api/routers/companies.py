import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import DB, Member
from app.api.routers.campaigns import campaigns_for_company
from app.models import AgentRun, Company, CompanyStatus

router = APIRouter(prefix="/companies", tags=["companies"])


def _company_dict(c: Company) -> dict:
    return {
        "id": str(c.id),
        "domain": c.domain,
        "website_url": c.website_url,
        "display_name": c.display_name,
        "status": c.status,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


@router.get("")
def list_companies(
    member: Member,
    db: DB,
    q: str | None = Query(default=None, max_length=200),
    status_: CompanyStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    stmt = select(Company).where(Company.workspace_id == member.workspace_id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(Company.domain.ilike(like), func.lower(Company.display_name).like(like)))
    if status_:
        stmt = stmt.where(Company.status == status_)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Company.created_at.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [_company_dict(c) for c in rows]}


@router.get("/{company_id}")
def get_company(company_id: uuid.UUID, member: Member, db: DB) -> dict:
    c = db.scalar(select(Company).where(Company.id == company_id, Company.workspace_id == member.workspace_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.workspace_id == member.workspace_id, AgentRun.subject_type == "company", AgentRun.subject_id == c.id)
        .order_by(AgentRun.created_at.desc())
    ).all()
    return {
        **_company_dict(c),
        "campaigns": campaigns_for_company(db, c),
        "runs": [{"id": str(r.id), "agent": r.agent, "status": r.status, "created_at": r.created_at} for r in runs],
        # Research artefacts arrive with Milestone 2; until then the dossier is honestly empty.
        "evidence": [],
        "icp_assessment": None,
        "intent_assessment": None,
    }
