import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import DB, Member, Operator, request_context
from app.api.routers.campaigns import campaigns_for_company
from app.api.routers.contacts import contact_dict, current_contacts
from app.integrations.runtime import llm_block_reason
from app.models import (
    AgentRun,
    Company,
    CompanyEvidence,
    CompanyStatus,
    IcpAssessment,
    IntentAssessment,
    ResearchDocument,
)
from app.services.audit import RequestContext
from app.services.research.requests import (
    QueueUnavailable,
    active_run,
    assessment_summary,
    latest_assessments,
    latest_intents,
    queue_people,
    queue_research,
)
from app.services.research.sources import CATEGORY_LABELS
from app.services.scoring.icp import ICP_CRITERIA
from app.services.scoring.intent import INTENT_SIGNALS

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


def _run_dict(r: AgentRun | None) -> dict | None:
    if r is None:
        return None
    return {"id": str(r.id), "agent": r.agent, "status": r.status, "created_at": r.created_at,
            "started_at": r.started_at, "finished_at": r.finished_at, "error": r.error}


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
    icp = latest_assessments(db, [c.id for c in rows])
    intent = latest_intents(db, [c.id for c in rows])
    return {"total": total, "items": [{**_company_dict(c), "icp": assessment_summary(icp.get(c.id)),
                                       "intent": intent.get(c.id)} for c in rows]}


def _get(db, member, company_id: uuid.UUID) -> Company:
    c = db.scalar(select(Company).where(Company.id == company_id, Company.workspace_id == member.workspace_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return c


@router.get("/{company_id}")
def get_company(company_id: uuid.UUID, member: Member, db: DB) -> dict:
    c = _get(db, member, company_id)
    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.workspace_id == member.workspace_id, AgentRun.subject_type == "company", AgentRun.subject_id == c.id)
        .order_by(AgentRun.created_at.desc())
    ).all()
    assessment = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == c.id)
                           .order_by(IcpAssessment.version.desc()).limit(1))
    intent = db.scalar(select(IntentAssessment).where(IntentAssessment.company_id == c.id)
                       .order_by(IntentAssessment.version.desc()).limit(1))
    evidence, documents = [], []
    # Sources: from the latest finished research run (so a failed run still shows what it retrieved).
    finished = next((r for r in runs if r.agent == "company_research" and r.finished_at is not None), None)
    docs_run_id = finished.id if finished else (assessment.run_id if assessment else None)
    if docs_run_id:
        docs = db.scalars(select(ResearchDocument).where(ResearchDocument.run_id == docs_run_id)
                          .order_by(ResearchDocument.retrieved_at)).all()
        documents = [{
            "id": str(d.id), "url": d.url, "final_url": d.final_url, "title": d.title,
            "source_category": d.source_category, "category_label": CATEGORY_LABELS.get(d.source_category),
            "reliability": float(d.reliability), "origin": d.origin, "search_query": d.search_query,
            "http_status": d.http_status, "fetch_method": d.fetch_method, "published_at": d.published_at,
            "retrieved_at": d.retrieved_at, "error": d.error, "chars": len(d.body_text or ""),
        } for d in docs]
    if assessment and assessment.run_id:
        doc_by_id = {d.id: d for d in db.scalars(select(ResearchDocument).where(
            ResearchDocument.run_id == assessment.run_id))}
        items = db.scalars(select(CompanyEvidence).where(CompanyEvidence.run_id == assessment.run_id,
                                                         CompanyEvidence.duplicate_of.is_(None))
                           .order_by(CompanyEvidence.confidence.desc())).all()
        for e in items:
            d = doc_by_id.get(e.document_id)
            evidence.append({
                "id": str(e.id), "claim": e.claim, "excerpt": e.excerpt, "claim_type": e.claim_type,
                "source_category": e.source_category, "category_label": CATEGORY_LABELS.get(e.source_category),
                "reliability": float(e.reliability), "confidence": float(e.confidence),
                "verbatim_verified": e.verbatim_verified, "published_at": e.published_at,
                "retrieved_at": e.retrieved_at, "freshness_days": e.freshness_days,
                "criterion_tags": e.criterion_tags, "is_fact": float(e.confidence) >= 0.5,
                "source_url": (d.final_url or d.url) if d else None, "source_title": d.title if d else None,
                "document_id": str(e.document_id),
            })
    return {
        **_company_dict(c),
        "campaigns": campaigns_for_company(db, c),
        "runs": [_run_dict(r) for r in runs],
        "active_run": _run_dict(active_run(db, c)),
        "evidence": evidence,
        "documents": documents,
        "documents_run_id": str(docs_run_id) if docs_run_id else None,
        "icp_assessment": None if assessment is None else {
            "id": str(assessment.id), "version": assessment.version, "score": float(assessment.total_score),
            "known_max": assessment.known_max, "coverage": float(assessment.coverage),
            "decision": assessment.decision, "criteria": assessment.criteria, "gates": assessment.gates,
            "model": assessment.model, "prompt_version": assessment.prompt_version,
            "samples": assessment.samples, "flags": assessment.flags,
            "created_at": assessment.created_at, "run_id": str(assessment.run_id) if assessment.run_id else None,
        },
        "rubric": [{"key": k.key, "label": k.label, "max": k.max} for k in ICP_CRITERIA],
        "intent_assessment": None if intent is None else {
            "id": str(intent.id), "version": intent.version, "score": float(intent.total_score),
            "known_max": intent.known_max, "coverage": float(intent.coverage), "band": intent.band,
            "signals": intent.signals, "top_trigger": intent.top_trigger, "model": intent.model,
            "prompt_version": intent.prompt_version, "created_at": intent.created_at,
            "run_id": str(intent.run_id) if intent.run_id else None,
        },
        "intent_rubric": [{"key": k.key, "label": k.label, "max": k.max} for k in INTENT_SIGNALS],
        "contacts": [contact_dict(x) for x in current_contacts(db, c.id)],
        "active_people_run": _run_dict(next((r for r in runs if r.agent == "decision_makers"
                                             and r.status.value in ("queued", "running")), None)),
    }


@router.post("/{company_id}/research", status_code=status.HTTP_202_ACCEPTED)
def research(company_id: uuid.UUID, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    c = _get(db, member, company_id)
    if reason := llm_block_reason(db, member.workspace_id):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    try:
        run, created = queue_research(db, company=c, user_id=member.user_id, ctx=ctx)
    except QueueUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The background job queue is unavailable. Start Redis and the worker, then retry.")
    return {"run": _run_dict(run), "created": created}


@router.post("/{company_id}/contacts/discover", status_code=status.HTTP_202_ACCEPTED)
def discover_contacts(company_id: uuid.UUID, member: Operator, db: DB,
                      ctx: RequestContext = Depends(request_context)) -> dict:
    c = _get(db, member, company_id)
    if reason := llm_block_reason(db, member.workspace_id):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    has_assessment = db.scalar(select(IcpAssessment.id).where(IcpAssessment.company_id == c.id).limit(1))
    if not has_assessment:
        raise HTTPException(status.HTTP_409_CONFLICT, "Research this company first: decision-maker discovery "
                                                      "uses the research sources and the company's size.")
    if c.status == CompanyStatus.disqualified:
        raise HTTPException(status.HTTP_409_CONFLICT, "This company was not qualified; contacts are not searched.")
    try:
        run, created = queue_people(db, company=c, user_id=member.user_id, ctx=ctx)
    except QueueUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The background job queue is unavailable. Start Redis and the worker, then retry.")
    return {"run": _run_dict(run), "created": created}

