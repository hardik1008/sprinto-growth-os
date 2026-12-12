"""Approved claims, outreach settings, drafts and the review actions (Agents 8–10)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, Admin, Member, Operator, request_context
from app.integrations.runtime import get_google, get_llm, llm_block_reason
from app.models import (
    AgentRun,
    Approval,
    Campaign,
    CampaignCompany,
    ClaimKind,
    Company,
    Contact,
    ContactRank,
    DraftKind,
    DraftStatus,
    DraftVersion,
    EmailDraft,
    EmailMessage,
    IntentAssessment,
    ProductClaim,
    RunStatus,
    User,
    Workspace,
)
from app.services.audit import RequestContext, RunRecorder, record_audit
from app.services.drafting.agent import (
    AGENT,
    DraftingBlocked,
    _eval_ctx,
    active_approval,
    add_version,
    approval_valid,
    build_brief,
    drafting_block_reason,
    evaluate_message,
    footer,
    judge_draft,
    outreach_settings,
    recipient_gate,
    strip_footer,
)
from app.services.outreach.send import check, idempotency_key

router = APIRouter(tags=["drafts"])
OPEN = (DraftStatus.generating, DraftStatus.needs_review, DraftStatus.approved, DraftStatus.sending)


# ---------------------------------------------------------------- approved claims library
class ClaimIn(BaseModel):
    kind: ClaimKind
    title: str = Field(min_length=2, max_length=200)
    statement: str = Field(min_length=5, max_length=1000)
    url: str | None = Field(default=None, max_length=1000)
    active: bool = True


def _claim(c: ProductClaim) -> dict:
    return {"id": str(c.id), "kind": c.kind, "title": c.title, "statement": c.statement, "url": c.url,
            "active": c.active, "created_at": c.created_at, "updated_at": c.updated_at}


@router.get("/claims")
def list_claims(member: Member, db: DB) -> list[dict]:
    rows = db.scalars(select(ProductClaim).where(ProductClaim.workspace_id == member.workspace_id)
                      .order_by(ProductClaim.created_at)).all()
    return [_claim(c) for c in rows]


@router.post("/claims", status_code=status.HTTP_201_CREATED)
def create_claim(body: ClaimIn, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    if body.url and not body.url.startswith(("https://", "http://")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "URL must start with http:// or https://")
    c = ProductClaim(workspace_id=member.workspace_id, created_by=member.user_id, **body.model_dump())
    db.add(c)
    db.flush()
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="claim.created",
                 entity_type="product_claim", entity_id=c.id, after=body.model_dump(mode="json"), ctx=ctx)
    db.commit()
    return _claim(c)


@router.put("/claims/{claim_id}")
def update_claim(claim_id: uuid.UUID, body: ClaimIn, member: Admin, db: DB,
                 ctx: RequestContext = Depends(request_context)) -> dict:
    c = db.scalar(select(ProductClaim).where(ProductClaim.id == claim_id,
                                             ProductClaim.workspace_id == member.workspace_id))
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Claim not found")
    before = _claim(c)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="claim.updated",
                 entity_type="product_claim", entity_id=c.id,
                 before={k: before[k] for k in ("title", "statement", "active")},
                 after=body.model_dump(mode="json"), ctx=ctx)
    db.commit()
    return _claim(c)


# ---------------------------------------------------------------- outreach settings
class OutreachIn(BaseModel):
    sender_name: str = Field(default="", max_length=120)
    sender_title: str = Field(default="", max_length=120)
    sender_company: str = Field(default="Sprinto", max_length=120)
    signature: str = Field(default="", max_length=600)
    opt_out_line: str = Field(default="", max_length=300)
    meeting_minutes: int = Field(default=30, ge=15, le=60)
    daily_send_limit: int = Field(default=20, ge=1, le=200)
    follow_up_days: list[int] = Field(default=[3, 7], max_length=2)


@router.get("/workspace/outreach")
def get_outreach(member: Member, db: DB) -> dict:
    ws = db.get(Workspace, member.workspace_id)
    o = (ws.settings or {}).get("outreach", {})
    return {**OutreachIn().model_dump(), **o, "footer_preview": footer(outreach_settings(ws))}


@router.put("/workspace/outreach")
def put_outreach(body: OutreachIn, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    if any(d < 1 or d > 30 for d in body.follow_up_days) or body.follow_up_days != sorted(body.follow_up_days):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Follow-up days must be increasing, 1–30")
    ws = db.get(Workspace, member.workspace_id)
    before = (ws.settings or {}).get("outreach", {})
    ws.settings = {**(ws.settings or {}), "outreach": body.model_dump()}
    record_audit(db, workspace_id=ws.id, actor_user_id=member.user_id, action="workspace.outreach_updated",
                 entity_type="workspace", entity_id=ws.id, before=before, after=body.model_dump(), ctx=ctx)
    db.commit()
    return {**body.model_dump(), "footer_preview": footer(outreach_settings(ws))}


# ---------------------------------------------------------------- serialisation
def _rules_used(db, v: DraftVersion) -> list[dict]:
    from app.models import LearningRule

    out = []
    for rid in v.learning_rule_ids or []:
        r = db.get(LearningRule, uuid.UUID(rid))
        if r is not None:
            out.append({"id": rid, "rule_key": r.rule_key, "version": r.version, "text": r.body})
    return out


def _version(db, v: DraftVersion) -> dict:
    a = active_approval(db, v.id)
    approver = db.get(User, a.approved_by) if a and a.approved_by else None
    return {"id": str(v.id), "version_no": v.version_no, "to_email": v.to_email, "to_name": v.to_name,
            "contact_id": str(v.contact_id), "subject": v.subject, "body_text": v.body_text,
            "content_sha256": v.content_sha256, "author": v.author, "claims": v.claims,
            "quality_score": float(v.quality_score) if v.quality_score is not None else None,
            "quality_breakdown": v.quality_breakdown, "hard_failures": v.hard_failures, "model": v.model,
            "prompt_version": v.prompt_version, "note": v.note, "created_at": v.created_at,
            "learning_rules": _rules_used(db, v),
            "approval": None if a is None else {"approved_at": a.approved_at, "override_reason": a.override_reason,
                                                "approved_by": approver.full_name if approver else None}}


def _summary(db, d: EmailDraft, company: Company, contact: Contact, v: DraftVersion | None) -> dict:
    valid, why = approval_valid(db, d) if v else (False, "No version")
    intent = db.scalar(select(IntentAssessment.band).where(IntentAssessment.company_id == company.id)
                       .order_by(IntentAssessment.version.desc()).limit(1))
    return {"id": str(d.id), "kind": d.kind, "status": d.status, "error": d.error,
            "rejected_reason": d.rejected_reason, "created_at": d.created_at, "updated_at": d.updated_at,
            "company": {"id": str(company.id), "domain": company.domain, "display_name": company.display_name},
            "contact": {"id": str(contact.id), "full_name": contact.full_name, "title": contact.title,
                        "email": contact.email, "email_status": contact.email_status},
            "intent_band": intent,
            "current": None if v is None else {
                "id": str(v.id), "version_no": v.version_no, "subject": v.subject,
                "quality_score": float(v.quality_score) if v.quality_score is not None else None,
                "hard_failures": len(v.hard_failures)},
            "approval_valid": valid, "approval_state": why}


def _get_draft(db, member, draft_id: uuid.UUID, lock: bool = False) -> EmailDraft:
    stmt = select(EmailDraft).where(EmailDraft.id == draft_id, EmailDraft.workspace_id == member.workspace_id)
    d = db.scalar(stmt.with_for_update() if lock else stmt)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    return d


# ---------------------------------------------------------------- creating drafts
def _queue(db, member, d: EmailDraft, ctx, instruction: str | None = None) -> AgentRun:
    from app.jobs import JobQueueUnavailable, enqueue_draft

    run = AgentRun(workspace_id=d.workspace_id, agent=AGENT, subject_type="company", subject_id=d.company_id,
                   status=RunStatus.queued, triggered_by=member.user_id,
                   input={"draft_id": str(d.id), "instruction": instruction})
    db.add(run)
    db.flush()
    d.run_id, d.status = run.id, DraftStatus.generating
    RunRecorder(db, run).event("queued", "Drafting queued")
    db.commit()
    try:
        enqueue_draft(run.id)
    except JobQueueUnavailable:
        db.refresh(run)
        RunRecorder.resume(db, run).fail("The job queue (Redis) is unavailable, so drafting could not start.")
        d.status = DraftStatus.needs_review if d.current_version_id else DraftStatus.failed
        d.error = "Job queue unavailable"
        db.commit()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The background job queue is unavailable. Start Redis and the worker, then retry.")
    return run


def _create_for_company(db, member, company: Company, ctx, campaign_id=None) -> tuple[EmailDraft, bool]:
    existing = db.scalar(select(EmailDraft).where(EmailDraft.company_id == company.id,
                                                  EmailDraft.kind == DraftKind.first_touch,
                                                  EmailDraft.status.in_(OPEN + (DraftStatus.sent,))))
    if existing:
        return existing, False
    contact = db.scalar(select(Contact).where(Contact.company_id == company.id, Contact.is_current,
                                              Contact.rank == ContactRank.primary))
    if contact is None:
        raise DraftingBlocked("No primary decision-maker for this company yet.")
    if contact.email_status.value in ("invalid", "suppressed"):
        raise DraftingBlocked(f"The primary contact's address is {contact.email_status.value}; choose another contact.")
    brief = build_brief(db, company, contact)
    if campaign_id is None:
        campaign_id = db.scalar(select(CampaignCompany.campaign_id).where(CampaignCompany.company_id == company.id)
                                .order_by(CampaignCompany.created_at.desc()).limit(1))
    d = EmailDraft(workspace_id=company.workspace_id, company_id=company.id, contact_id=contact.id,
                   campaign_id=campaign_id, kind=DraftKind.first_touch, status=DraftStatus.generating, brief=brief,
                   created_by=member.user_id)
    db.add(d)
    db.flush()
    record_audit(db, workspace_id=company.workspace_id, actor_user_id=member.user_id, action="draft.requested",
                 entity_type="email_draft", entity_id=d.id, after={"company": company.domain,
                                                                    "contact": contact.full_name}, ctx=ctx)
    _queue(db, member, d, ctx)
    return d, True


def _precheck(db, member) -> None:
    if reason := llm_block_reason(db, member.workspace_id):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    if reason := drafting_block_reason(db, db.get(Workspace, member.workspace_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)


@router.post("/companies/{company_id}/drafts", status_code=status.HTTP_202_ACCEPTED)
def draft_company(company_id: uuid.UUID, member: Operator, db: DB,
                  ctx: RequestContext = Depends(request_context)) -> dict:
    company = db.scalar(select(Company).where(Company.id == company_id, Company.workspace_id == member.workspace_id))
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    _precheck(db, member)
    try:
        d, created = _create_for_company(db, member, company, ctx)
    except DraftingBlocked as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return {"draft_id": str(d.id), "created": created}


@router.post("/campaigns/{campaign_id}/drafts", status_code=status.HTTP_202_ACCEPTED)
def draft_campaign(campaign_id: uuid.UUID, member: Operator, db: DB,
                   ctx: RequestContext = Depends(request_context)) -> dict:
    camp = db.scalar(select(Campaign).where(Campaign.id == campaign_id, Campaign.workspace_id == member.workspace_id))
    if camp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    _precheck(db, member)
    companies = db.scalars(select(Company).join(CampaignCompany, CampaignCompany.company_id == Company.id)
                           .where(CampaignCompany.campaign_id == camp.id)).all()
    created, existing, skipped = 0, 0, []
    for c in companies[:100]:
        try:
            _, was_created = _create_for_company(db, member, c, ctx, campaign_id=camp.id)
            created += was_created
            existing += not was_created
        except DraftingBlocked as exc:
            db.rollback()
            skipped.append({"domain": c.domain, "reason": str(exc)})
    return {"created": created, "existing": existing, "skipped": skipped}


# ---------------------------------------------------------------- review queue
@router.get("/drafts")
def list_drafts(member: Member, db: DB, status_: DraftStatus | None = Query(default=None, alias="status"),
                limit: int = Query(default=200, ge=1, le=500)) -> dict:
    stmt = (select(EmailDraft, Company, Contact).join(Company, Company.id == EmailDraft.company_id)
            .join(Contact, Contact.id == EmailDraft.contact_id).where(EmailDraft.workspace_id == member.workspace_id))
    if status_:
        stmt = stmt.where(EmailDraft.status == status_)
    rows = db.execute(stmt.order_by(EmailDraft.updated_at.desc()).limit(limit)).all()
    versions = {v.id: v for v in db.scalars(select(DraftVersion).where(
        DraftVersion.id.in_([d.current_version_id for d, _, _ in rows if d.current_version_id])))} if rows else {}
    counts = dict(db.execute(select(EmailDraft.status, func.count()).where(
        EmailDraft.workspace_id == member.workspace_id).group_by(EmailDraft.status)).all())
    order = {"high": 0, "medium": 1, "low": 2, "unknown": 3, None: 4}
    items = [_summary(db, d, co, ct, versions.get(d.current_version_id)) for d, co, ct in rows]
    items.sort(key=lambda x: (x["status"] != DraftStatus.needs_review, order.get(x["intent_band"], 4)))
    return {"items": items, "counts": {k.value: v for k, v in counts.items()}}


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: uuid.UUID, member: Member, db: DB) -> dict:
    d = _get_draft(db, member, draft_id)
    company, contact = db.get(Company, d.company_id), db.get(Contact, d.contact_id)
    versions = db.scalars(select(DraftVersion).where(DraftVersion.draft_id == d.id)
                          .order_by(DraftVersion.version_no.desc())).all()
    current = next((v for v in versions if v.id == d.current_version_id), None)
    gate, gate_reason = recipient_gate(contact, current.to_email) if current else ("blocked", "No version")
    alternatives = db.scalars(select(Contact).where(Contact.company_id == d.company_id, Contact.is_current,
                                                    Contact.rank != ContactRank.rejected, Contact.id != contact.id)).all()
    run = db.get(AgentRun, d.run_id) if d.run_id else None
    mailer = get_google(db, d.workspace_id)
    sc = check(db, d, mailbox=mailer.account_email if mailer else None)
    sent = db.scalar(select(EmailMessage).where(EmailMessage.idempotency_key == idempotency_key(current.id))) \
        if current else None
    return {**_summary(db, d, company, contact, current), "brief": d.brief,
            "send_check": {"ok": sc.ok, "reasons": sc.reasons, "mailbox": mailer.account_email if mailer else None},
            "message": None if sent is None else {"id": str(sent.id), "status": sent.status, "error": sent.error,
                                                   "occurred_at": sent.occurred_at},
            "thread_id": str(d.thread_id) if d.thread_id else None,
            "versions": [_version(db, v) for v in versions],
            "recipient_gate": {"verdict": gate, "reason": gate_reason},
            "contact": {"id": str(contact.id), "full_name": contact.full_name, "title": contact.title,
                        "email": contact.email, "email_status": contact.email_status, "score": float(contact.score)},
            "alternatives": [{"id": str(c.id), "full_name": c.full_name, "title": c.title, "email": c.email,
                              "email_status": c.email_status, "rank": c.rank} for c in alternatives],
            "run": None if run is None else {"id": str(run.id), "status": run.status, "error": run.error}}


# ---------------------------------------------------------------- review actions
class EditIn(BaseModel):
    base_version_id: uuid.UUID
    subject: str = Field(min_length=1, max_length=300)
    body_text: str = Field(min_length=1, max_length=8000)
    note: str | None = Field(default=None, max_length=500)


def _require_current(d: EmailDraft, base_version_id: uuid.UUID) -> None:
    if d.current_version_id != base_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "The draft changed since you opened it. Reload and try again.")


def _reevaluate(db, d: EmailDraft, contact: Contact, subject: str, body: str, claims: list) -> tuple:
    ws = db.get(Workspace, d.workspace_id)
    message = strip_footer(body, ws)
    ec = _eval_ctx(db, d)
    llm = get_llm(db, d.workspace_id)
    verdict, err = (judge_draft(llm, ec, contact, subject, message, claims, db, d.workspace_id, None)
                    if llm else (None, "no language model connected"))
    return evaluate_message(ec, contact, contact.email, subject, message, claims, verdict), err, llm


@router.post("/drafts/{draft_id}/edit")
def edit_draft(draft_id: uuid.UUID, body: EditIn, member: Operator, db: DB,
               ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status not in (DraftStatus.needs_review, DraftStatus.approved):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {d.status.value.replace('_', ' ')} draft cannot be edited")
    _require_current(d, body.base_version_id)
    prev = db.get(DraftVersion, d.current_version_id)
    contact = db.get(Contact, d.contact_id)
    if body.subject == prev.subject and body.body_text == prev.body_text:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing changed")
    # The edited text keeps the agent's claim list; the judge flags claims the edit no longer supports.
    q, err, llm = _reevaluate(db, d, contact, body.subject, body.body_text, prev.claims)
    v = add_version(db, d, contact=contact, subject=body.subject, body_text=body.body_text, claims=prev.claims, q=q,
                    author="human", model=getattr(llm, "model", None), note=body.note, user_id=member.user_id,
                    judge_error=err)
    was_approved = d.status == DraftStatus.approved
    d.status = DraftStatus.needs_review
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.edited",
                 entity_type="email_draft", entity_id=d.id,
                 before={"version": prev.version_no, "sha256": prev.content_sha256},
                 after={"version": v.version_no, "sha256": v.content_sha256, "approval_invalidated": was_approved},
                 ctx=ctx)
    db.commit()
    return get_draft(draft_id, member, db)


class ApproveIn(BaseModel):
    version_id: uuid.UUID
    override_reason: str | None = Field(default=None, max_length=500)


@router.post("/drafts/{draft_id}/approve")
def approve(draft_id: uuid.UUID, body: ApproveIn, member: Operator, db: DB,
            ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status != DraftStatus.needs_review:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {d.status.value.replace('_', ' ')} draft cannot be approved")
    _require_current(d, body.version_id)
    v = db.get(DraftVersion, d.current_version_id)
    contact = db.get(Contact, v.contact_id)
    reasons = []
    if v.hard_failures:
        reasons.append(f"{len(v.hard_failures)} hard failure(s)")
    gate, why = recipient_gate(contact, v.to_email)
    if gate == "blocked":
        raise HTTPException(status.HTTP_409_CONFLICT, why)
    if gate == "override":
        reasons.append(why)
    override = (body.override_reason or "").strip()
    if reasons and len(override) < 10:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Approval needs a written reason (at least 10 characters) because: " + "; ".join(reasons))
    from app.services.drafting.quality import content_hash

    if content_hash(v.to_email, v.subject, v.body_text) != v.content_sha256:
        raise HTTPException(status.HTTP_409_CONFLICT, "Stored content does not match its hash; cannot approve")
    db.add(Approval(draft_version_id=v.id, content_sha256=v.content_sha256, approved_by=member.user_id,
                    override_reason=override or None))
    d.status = DraftStatus.approved
    from app.services.learning import learn_from_approval

    learn_from_approval(db, d, v)  # records the reviewer's edit (if any); never blocks the approval
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.approved",
                 entity_type="email_draft", entity_id=d.id,
                 after={"version": v.version_no, "sha256": v.content_sha256, "override_reason": override or None,
                        "quality": float(v.quality_score) if v.quality_score is not None else None}, ctx=ctx)
    db.commit()
    return get_draft(draft_id, member, db)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/drafts/{draft_id}/revoke")
def revoke(draft_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
           ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status != DraftStatus.approved:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an approved draft can have its approval revoked")
    a = active_approval(db, d.current_version_id)
    if a:
        a.revoked_at, a.revoke_reason = datetime.now(UTC), body.reason
    d.status = DraftStatus.needs_review
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.approval_revoked",
                 entity_type="email_draft", entity_id=d.id, after={"reason": body.reason}, ctx=ctx)
    db.commit()
    return get_draft(draft_id, member, db)


@router.post("/drafts/{draft_id}/reject")
def reject(draft_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
           ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status not in (DraftStatus.needs_review, DraftStatus.approved, DraftStatus.failed):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {d.status.value.replace('_', ' ')} draft cannot be rejected")
    if d.current_version_id and (a := active_approval(db, d.current_version_id)):
        a.revoked_at, a.revoke_reason = datetime.now(UTC), f"Rejected: {body.reason}"
    d.status, d.rejected_reason = DraftStatus.rejected, body.reason
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.rejected",
                 entity_type="email_draft", entity_id=d.id, after={"reason": body.reason}, ctx=ctx)
    db.commit()
    return get_draft(draft_id, member, db)


class RegenerateIn(BaseModel):
    instruction: str | None = Field(default=None, max_length=1000)


@router.post("/drafts/{draft_id}/regenerate", status_code=status.HTTP_202_ACCEPTED)
def regenerate(draft_id: uuid.UUID, body: RegenerateIn, member: Operator, db: DB,
               ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status not in (DraftStatus.needs_review, DraftStatus.approved, DraftStatus.failed, DraftStatus.rejected):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {d.status.value.replace('_', ' ')} draft cannot be regenerated")
    _precheck(db, member)
    if d.current_version_id and (a := active_approval(db, d.current_version_id)):
        a.revoked_at, a.revoke_reason = datetime.now(UTC), "Regeneration requested"
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.regenerate_requested",
                 entity_type="email_draft", entity_id=d.id, after={"instruction": body.instruction}, ctx=ctx)
    run = _queue(db, member, d, ctx, instruction=body.instruction)
    return {"run_id": str(run.id)}


class RecipientIn(BaseModel):
    base_version_id: uuid.UUID
    contact_id: uuid.UUID


@router.post("/drafts/{draft_id}/recipient")
def change_recipient(draft_id: uuid.UUID, body: RecipientIn, member: Operator, db: DB,
                     ctx: RequestContext = Depends(request_context)) -> dict:
    d = _get_draft(db, member, draft_id, lock=True)
    if d.status not in (DraftStatus.needs_review, DraftStatus.approved):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {d.status.value.replace('_', ' ')} draft cannot be changed")
    _require_current(d, body.base_version_id)
    new = db.scalar(select(Contact).where(Contact.id == body.contact_id, Contact.company_id == d.company_id,
                                          Contact.is_current, Contact.rank != ContactRank.rejected))
    if new is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose a current, non-rejected contact at the same company")
    prev = db.get(DraftVersion, d.current_version_id)
    old = db.get(Contact, d.contact_id)
    old_first, new_first = old.full_name.split()[0], new.full_name.split()[0]
    body_text = re.sub(rf"^(\s*(?:hi|hello|hey|dear)\s+){re.escape(old_first)}\b", rf"\g<1>{new_first}",
                       prev.body_text, count=1, flags=re.IGNORECASE)
    d.contact_id = new.id
    q, err, llm = _reevaluate(db, d, new, prev.subject, body_text, prev.claims)
    v = add_version(db, d, contact=new, subject=prev.subject, body_text=body_text, claims=prev.claims, q=q,
                    author="human", model=getattr(llm, "model", None), user_id=member.user_id, judge_error=err,
                    note=f"Recipient changed from {old.full_name} to {new.full_name}")
    d.status = DraftStatus.needs_review
    record_audit(db, workspace_id=d.workspace_id, actor_user_id=member.user_id, action="draft.recipient_changed",
                 entity_type="email_draft", entity_id=d.id, before={"contact": old.full_name, "email": old.email},
                 after={"contact": new.full_name, "email": new.email, "version": v.version_no}, ctx=ctx)
    db.commit()
    return get_draft(draft_id, member, db)
