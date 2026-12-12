"""Meetings (Agent 14) and the CRM outbox (Agent 15)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.api.deps import DB, Admin, Member, Operator, request_context
from app.integrations.runtime import get_crm, get_google
from app.models import (
    Company,
    Contact,
    CrmEvent,
    CrmEventStatus,
    EmailThread,
    Meeting,
    MeetingProposal,
    MeetingStatus,
    ProposalStatus,
    Workspace,
)
from app.services.audit import RequestContext, record_audit
from app.services.scheduling.rules import format_slot
from app.services.scheduling.service import (
    SchedulingError,
    available_slots,
    book,
    cancel,
    propose,
    rules_for,
)

router = APIRouter(tags=["meetings"])


def _err(exc: SchedulingError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT if exc.conflict else status.HTTP_502_BAD_GATEWAY, str(exc))


def _thread(db, member, thread_id, lock=False) -> EmailThread:
    stmt = select(EmailThread).where(EmailThread.id == thread_id, EmailThread.workspace_id == member.workspace_id)
    t = db.scalar(stmt.with_for_update() if lock else stmt)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return t


def meeting_dict(db, m: Meeting) -> dict:
    company = db.get(Company, m.company_id)
    contact = db.get(Contact, m.contact_id) if m.contact_id else None
    return {"id": str(m.id), "status": m.status, "starts_at": m.starts_at, "ends_at": m.ends_at,
            "timezone": m.timezone, "label": format_slot(m.starts_at, rules_for(db.get(Workspace, m.workspace_id))),
            "attendee_email": m.attendee_email, "attendee_response": m.attendee_response, "meet_link": m.meet_link,
            "html_link": m.html_link, "error": m.error, "cancel_reason": m.cancel_reason,
            "thread_id": str(m.thread_id) if m.thread_id else None,
            "company": {"id": str(company.id), "domain": company.domain, "display_name": company.display_name},
            "contact": None if contact is None else {"full_name": contact.full_name, "title": contact.title}}


# ---------------------------------------------------------------- settings
class MeetingSettingsIn(BaseModel):
    timezone: str = "Asia/Kolkata"
    day_start: str = Field(default="10:00", pattern=r"^\d{2}:\d{2}$")
    day_end: str = Field(default="18:00", pattern=r"^\d{2}:\d{2}$")
    buffer_minutes: int = Field(default=15, ge=5, le=120)
    min_notice_hours: int = Field(default=12, ge=1, le=168)
    horizon_days: int = Field(default=10, ge=2, le=30)
    slots_to_offer: int = Field(default=3, ge=1, le=5)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(v)
        except (KeyError, ValueError):
            raise ValueError("Unknown IANA time zone") from None
        return v

    @field_validator("day_end")
    @classmethod
    def _order(cls, v: str, info) -> str:
        if info.data.get("day_start") and v <= info.data["day_start"]:
            raise ValueError("The day must end after it starts")
        return v


@router.get("/workspace/meetings")
def get_meeting_settings(member: Member, db: DB) -> dict:
    ws = db.get(Workspace, member.workspace_id)
    r = rules_for(ws)
    return {**MeetingSettingsIn().model_dump(), **((ws.settings or {}).get("meetings") or {}),
            "meeting_minutes": r.minutes}


@router.put("/workspace/meetings")
def put_meeting_settings(body: MeetingSettingsIn, member: Admin, db: DB,
                         ctx: RequestContext = Depends(request_context)) -> dict:
    ws = db.get(Workspace, member.workspace_id)
    before = (ws.settings or {}).get("meetings")
    ws.settings = {**(ws.settings or {}), "meetings": body.model_dump()}
    record_audit(db, workspace_id=ws.id, actor_user_id=member.user_id, action="workspace.meeting_rules_updated",
                 entity_type="workspace", entity_id=ws.id, before=before, after=body.model_dump(), ctx=ctx)
    db.commit()
    return get_meeting_settings(member, db)


# ---------------------------------------------------------------- scheduling
@router.get("/threads/{thread_id}/slots")
def slots(thread_id: uuid.UUID, member: Member, db: DB) -> dict:
    t = _thread(db, member, thread_id)
    cal = get_google(db, member.workspace_id)
    if cal is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect the Google calendar on the Integrations page first.")
    ws = db.get(Workspace, member.workspace_id)
    rules = rules_for(ws)
    try:
        found = available_slots(db, ws, cal)
    except SchedulingError as exc:
        raise _err(exc) from None
    proposal = db.scalar(select(MeetingProposal).where(MeetingProposal.thread_id == t.id)
                         .order_by(MeetingProposal.created_at.desc()).limit(1))
    return {"slots": [{"start": s.isoformat(), "label": format_slot(s, rules)} for s in found],
            "rules": {"minutes": rules.minutes, "buffer_minutes": int(rules.buffer.total_seconds() // 60),
                      "day_start": rules.day_start.strftime("%H:%M"), "day_end": rules.day_end.strftime("%H:%M"),
                      "timezone": rules.tz},
            "proposal": None if proposal is None else {
                "id": str(proposal.id), "status": proposal.status, "slots": proposal.slots,
                "accepted_slot": proposal.accepted_slot, "draft_id": str(proposal.draft_id) if proposal.draft_id else None,
                "expires_at": proposal.expires_at},
            "meetings": [meeting_dict(db, m) for m in db.scalars(select(Meeting).where(Meeting.thread_id == t.id)
                                                                 .order_by(Meeting.starts_at.desc()))]}


@router.post("/threads/{thread_id}/propose-times")
def propose_times(thread_id: uuid.UUID, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)
                  ) -> dict:
    t = _thread(db, member, thread_id, lock=True)
    try:
        d = propose(db, t, get_google(db, member.workspace_id), user_id=member.user_id, ctx=ctx)
    except SchedulingError as exc:
        db.rollback()
        raise _err(exc) from None
    return {"draft_id": str(d.id)}


class BookIn(BaseModel):
    start: datetime


@router.post("/threads/{thread_id}/meetings")
def book_meeting(thread_id: uuid.UUID, body: BookIn, member: Operator, db: DB,
                 ctx: RequestContext = Depends(request_context)) -> dict:
    t = _thread(db, member, thread_id, lock=True)
    if body.start.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The start time must include a time zone offset.")
    try:
        m = book(db, t, body.start, get_google(db, member.workspace_id), user_id=member.user_id, ctx=ctx)
    except SchedulingError as exc:
        db.rollback()
        raise _err(exc) from None
    return meeting_dict(db, m)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/meetings/{meeting_id}/cancel")
def cancel_meeting(meeting_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
                   ctx: RequestContext = Depends(request_context)) -> dict:
    m = db.scalar(select(Meeting).where(Meeting.id == meeting_id, Meeting.workspace_id == member.workspace_id)
                  .with_for_update())
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Meeting not found")
    try:
        cancel(db, m, body.reason, get_google(db, member.workspace_id), user_id=member.user_id, ctx=ctx)
    except SchedulingError as exc:
        db.rollback()
        raise _err(exc) from None
    return meeting_dict(db, m)


@router.get("/meetings")
def list_meetings(member: Member, db: DB, scope: str = Query("upcoming", pattern="^(upcoming|past|all)$")) -> dict:
    now = datetime.now(UTC)
    stmt = select(Meeting).where(Meeting.workspace_id == member.workspace_id)
    if scope == "upcoming":
        stmt = stmt.where(Meeting.ends_at >= now).order_by(Meeting.starts_at)
    elif scope == "past":
        stmt = stmt.where(Meeting.ends_at < now).order_by(Meeting.starts_at.desc())
    else:
        stmt = stmt.order_by(Meeting.starts_at.desc())
    pending = db.scalars(select(MeetingProposal).where(
        MeetingProposal.workspace_id == member.workspace_id,
        MeetingProposal.status.in_((ProposalStatus.drafted, ProposalStatus.sent, ProposalStatus.accepted)),
        MeetingProposal.expires_at > now)).all()
    booked_threads = set(db.scalars(select(Meeting.thread_id).where(Meeting.workspace_id == member.workspace_id,
                                                                    Meeting.status == MeetingStatus.booked)))
    props = []
    for p in pending:
        if p.thread_id in booked_threads:
            continue
        t = db.get(EmailThread, p.thread_id)
        company = db.get(Company, t.company_id)
        props.append({"id": str(p.id), "status": p.status, "slots": p.slots, "accepted_slot": p.accepted_slot,
                      "expires_at": p.expires_at, "thread_id": str(t.id),
                      "draft_id": str(p.draft_id) if p.draft_id else None,
                      "company": {"id": str(company.id), "domain": company.domain,
                                  "display_name": company.display_name}})
    return {"items": [meeting_dict(db, m) for m in db.scalars(stmt.limit(300))], "proposals": props,
            "calendar_connected": get_google(db, member.workspace_id) is not None}


# ---------------------------------------------------------------- CRM outbox
@router.get("/crm/outbox")
def crm_outbox(member: Member, db: DB, status_: CrmEventStatus | None = Query(None, alias="status")) -> dict:
    stmt = select(CrmEvent).where(CrmEvent.workspace_id == member.workspace_id)
    if status_:
        stmt = stmt.where(CrmEvent.status == status_)
    rows = db.scalars(stmt.order_by(CrmEvent.created_at.desc()).limit(200)).all()
    counts = dict(db.execute(select(CrmEvent.status, func.count()).where(
        CrmEvent.workspace_id == member.workspace_id).group_by(CrmEvent.status)).all())
    crm = get_crm(db, member.workspace_id)
    return {"connected": crm is not None, "provider": crm.key if crm else None,
            "counts": {k.value: v for k, v in counts.items()},
            "items": [{"id": str(e.id), "kind": e.kind, "event": e.payload.get("event"), "status": e.status,
                       "company": e.payload.get("company", {}).get("name"), "attempts": e.attempts,
                       "last_error": e.last_error, "created_at": e.created_at, "sent_at": e.sent_at,
                       "next_attempt_at": e.next_attempt_at} for e in rows]}


@router.post("/crm/events/{event_id}/retry")
def crm_retry(event_id: uuid.UUID, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    e = db.scalar(select(CrmEvent).where(CrmEvent.id == event_id, CrmEvent.workspace_id == member.workspace_id))
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if e.status != CrmEventStatus.failed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed events can be retried.")
    e.status, e.attempts, e.next_attempt_at = CrmEventStatus.pending, 0, None
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="crm.event_retried",
                 entity_type="crm_event", entity_id=e.id, ctx=ctx)
    db.commit()
    return {"id": str(e.id), "status": e.status}


@router.post("/crm/flush", status_code=status.HTTP_202_ACCEPTED)
def crm_flush(member: Operator, db: DB) -> dict:
    from app.jobs import JobQueueUnavailable, enqueue_crm_flush

    if get_crm(db, member.workspace_id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect a CRM on the Integrations page first.")
    try:
        enqueue_crm_flush(member.workspace_id)
    except JobQueueUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The background job queue is unavailable. Start Redis and the worker, then retry.") from None
    return {"queued": True}
