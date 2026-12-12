import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, Member, Operator, request_context
from app.core.config import get_settings
from app.integrations.runtime import llm_block_reason
from app.models import (
    Campaign,
    CampaignCompany,
    CampaignSource,
    CampaignStatus,
    Company,
    CompanyStatus,
)
from app.services.audit import RequestContext, record_audit
from app.services.intake import IntakeError, run_intake
from app.services.intake_parsing import (
    IntakeParseError,
    parse_csv,
    parse_text,
    parse_xlsx,
)

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


class CampaignSummary(BaseModel):
    id: uuid.UUID
    name: str
    status: CampaignStatus
    source: CampaignSource
    source_filename: str | None
    created_at: datetime
    company_count: int
    counts: dict


class PasteIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    websites: str = Field(min_length=1, max_length=200_000)


class StatusIn(BaseModel):
    status: CampaignStatus


class ResearchIn(BaseModel):
    # pending: never researched or last attempt failed; all: re-research every company in the campaign
    scope: str = Field(default="pending", pattern="^(pending|all)$")


def _intake_failed(exc: IntakeError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"message": str(exc), "report": exc.report})


@router.get("")
def list_campaigns(member: Member, db: DB) -> list[CampaignSummary]:
    counts = (
        select(CampaignCompany.campaign_id, func.count().label("n"))
        .group_by(CampaignCompany.campaign_id)
        .subquery()
    )
    rows = db.execute(
        select(Campaign, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.campaign_id == Campaign.id)
        .where(Campaign.workspace_id == member.workspace_id)
        .order_by(Campaign.created_at.desc())
    ).all()
    return [
        CampaignSummary(
            id=c.id, name=c.name, status=c.status, source=c.source, source_filename=c.source_filename,
            created_at=c.created_at, company_count=n, counts=c.intake_report.get("counts", {}),
        )
        for c, n in rows
    ]


@router.post("/paste", status_code=status.HTTP_201_CREATED)
def create_from_paste(
    body: PasteIn, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)
) -> dict:
    try:
        outcome = run_intake(
            db, workspace_id=member.workspace_id, user_id=member.user_id, name=body.name,
            rows=parse_text(body.websites), source=CampaignSource.manual, source_filename=None,
            max_rows=get_settings().intake_max_rows, ctx=ctx,
        )
        db.commit()
    except IntakeError as exc:
        db.rollback()
        raise _intake_failed(exc) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Another import changed these companies at the same time. Retry.") from None
    return {"id": str(outcome.campaign.id), "report": outcome.report}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def create_from_upload(
    member: Operator,
    db: DB,
    name: str = Form(min_length=1, max_length=200),
    file: UploadFile = File(...),
    ctx: RequestContext = Depends(request_context),
) -> dict:
    settings = get_settings()
    data = await file.read(settings.intake_max_bytes + 1)
    if len(data) > settings.intake_max_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File is larger than 2 MB")
    filename = (file.filename or "upload").rsplit("/", 1)[-1][:255]
    lower = filename.lower()
    try:
        if lower.endswith(".csv") or lower.endswith(".txt"):
            rows, source = parse_csv(data), CampaignSource.csv
        elif lower.endswith(".xlsx"):
            rows, source = parse_xlsx(data), CampaignSource.xlsx
        else:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a .csv or .xlsx file")
    except IntakeParseError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"message": str(exc), "report": None}) from None
    try:
        outcome = run_intake(
            db, workspace_id=member.workspace_id, user_id=member.user_id, name=name, rows=rows, source=source,
            source_filename=filename, max_rows=settings.intake_max_rows, ctx=ctx,
        )
        db.commit()
    except IntakeError as exc:
        db.rollback()
        raise _intake_failed(exc) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Another import changed these companies at the same time. Retry.") from None
    return {"id": str(outcome.campaign.id), "report": outcome.report}


def _get_campaign(db, member, campaign_id: uuid.UUID) -> Campaign:
    c = db.scalar(select(Campaign).where(Campaign.id == campaign_id, Campaign.workspace_id == member.workspace_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    return c


@router.get("/{campaign_id}")
def get_campaign(campaign_id: uuid.UUID, member: Member, db: DB) -> dict:
    c = _get_campaign(db, member, campaign_id)
    links = db.scalars(
        select(CampaignCompany).where(CampaignCompany.campaign_id == c.id).order_by(CampaignCompany.source_row)
    ).all()
    from app.services.research.requests import assessment_summary, latest_assessments

    icp = latest_assessments(db, [link.company_id for link in links])
    return {
        "id": str(c.id),
        "name": c.name,
        "status": c.status,
        "source": c.source,
        "source_filename": c.source_filename,
        "created_at": c.created_at,
        "intake_report": c.intake_report,
        "companies": [
            {
                "id": str(link.company.id),
                "domain": link.company.domain,
                "website_url": link.company.website_url,
                "display_name": link.company.display_name,
                "status": link.company.status,
                "raw_input": link.raw_input,
                "source_row": link.source_row,
                "icp": assessment_summary(icp.get(link.company_id)),
            }
            for link in links
        ],
    }


@router.patch("/{campaign_id}")
def update_status(
    campaign_id: uuid.UUID, body: StatusIn, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)
) -> dict:
    c = _get_campaign(db, member, campaign_id)
    before = c.status
    c.status = body.status
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="campaign.status_changed",
                 entity_type="campaign", entity_id=c.id, before={"status": before.value},
                 after={"status": body.status.value}, ctx=ctx)
    db.commit()
    return {"id": str(c.id), "status": c.status}


RESEARCHABLE = (CompanyStatus.pending, CompanyStatus.research_failed)
MAX_RESEARCH_BATCH = 100


@router.post("/{campaign_id}/research", status_code=status.HTTP_202_ACCEPTED)
def research_campaign(
    campaign_id: uuid.UUID, body: ResearchIn, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)
) -> dict:
    from app.services.research.requests import QueueUnavailable, queue_research

    c = _get_campaign(db, member, campaign_id)
    if reason := llm_block_reason(db, member.workspace_id):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    stmt = select(Company).join(CampaignCompany, CampaignCompany.company_id == Company.id).where(
        CampaignCompany.campaign_id == c.id)
    if body.scope == "pending":
        stmt = stmt.where(Company.status.in_(RESEARCHABLE))
    companies = db.scalars(stmt.order_by(CampaignCompany.source_row).limit(MAX_RESEARCH_BATCH)).all()
    queued = already = 0
    for company in companies:
        try:
            _, created = queue_research(db, company=company, user_id=member.user_id, ctx=ctx, campaign_id=c.id)
        except QueueUnavailable:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                                "The background job queue is unavailable. Start Redis and the worker, then retry.")
        queued += created
        already += not created
    return {"queued": queued, "already_running": already, "considered": len(companies)}


# Re-exported for the company router's "campaigns this company belongs to" lookup.
def campaigns_for_company(db, company: Company) -> list[dict]:
    rows = db.execute(
        select(Campaign.id, Campaign.name, CampaignCompany.created_at)
        .join(CampaignCompany, CampaignCompany.campaign_id == Campaign.id)
        .where(CampaignCompany.company_id == company.id)
        .order_by(CampaignCompany.created_at.desc())
    ).all()
    return [{"id": str(r.id), "name": r.name, "added_at": r.created_at} for r in rows]
