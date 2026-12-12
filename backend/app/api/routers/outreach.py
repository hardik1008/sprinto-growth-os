"""Sending (Agent 11), conversations and reply labels (Agent 12), follow-ups (Agent 13), mailbox status."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, Member, Operator, request_context
from app.integrations.runtime import get_google
from app.models import (
    Company,
    Contact,
    EmailDraft,
    EmailMessage,
    EmailThread,
    FollowUpStatus,
    FollowUpTask,
    MessageDirection,
    ReplyClassification,
    ReplyLabel,
    ThreadStatus,
    Workspace,
)
from app.services.audit import RequestContext, record_audit
from app.services.outreach.common import cancel_follow_ups
from app.services.outreach.replies import Decision, apply
from app.services.outreach.send import SendRefused, daily_limit, send_draft, sent_today

router = APIRouter(tags=["outreach"])


# ---------------------------------------------------------------- mailbox
@router.get("/mailbox")
def mailbox(member: Member, db: DB) -> dict:
    ws = db.get(Workspace, member.workspace_id)
    mailer = get_google(db, ws.id)
    unknown = db.scalar(select(func.count(EmailMessage.id)).where(
        EmailMessage.workspace_id == ws.id, EmailMessage.status == "sending")) or 0
    return {"connected": mailer is not None, "account": mailer.account_email if mailer else None,
            "sent_today": sent_today(db, ws), "daily_limit": daily_limit(ws), "timezone": ws.timezone,
            "last_sync": (ws.settings or {}).get("mailbox_sync"), "unknown_outcomes": unknown}


@router.post("/mailbox/sync", status_code=status.HTTP_202_ACCEPTED)
def mailbox_sync(member: Operator, db: DB) -> dict:
    from app.jobs import JobQueueUnavailable, enqueue_mail_sync

    if get_google(db, member.workspace_id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect a Google mailbox on the Integrations page first.")
    try:
        enqueue_mail_sync(member.workspace_id)
    except JobQueueUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The background job queue is unavailable. Start Redis and the worker, then retry.") from None
    return {"queued": True}


# ---------------------------------------------------------------- send
@router.post("/drafts/{draft_id}/send")
def send(draft_id: uuid.UUID, member: Operator, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    d = db.scalar(select(EmailDraft).where(EmailDraft.id == draft_id, EmailDraft.workspace_id == member.workspace_id))
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    try:
        msg = send_draft(db, d.id, get_google(db, member.workspace_id), user_id=member.user_id, ctx=ctx)
    except SendRefused as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT if exc.conflict else status.HTTP_502_BAD_GATEWAY,
                            str(exc)) from None
    return {"message_id": str(msg.id), "thread_id": str(msg.thread_id) if msg.thread_id else None,
            "status": msg.status}


# ---------------------------------------------------------------- threads
def _latest_label(db, thread_id) -> ReplyClassification | None:
    return db.scalar(select(ReplyClassification).join(EmailMessage, EmailMessage.id == ReplyClassification.message_id)
                     .where(EmailMessage.thread_id == thread_id).order_by(ReplyClassification.created_at.desc())
                     .limit(1))


def _label_dict(c: ReplyClassification | None) -> dict | None:
    if c is None:
        return None
    return {"id": str(c.id), "label": c.label, "confidence": float(c.confidence), "rationale": c.rationale,
            "evidence": c.evidence, "details": c.details, "classifier": c.classifier, "model": c.model,
            "action": c.action, "needs_review": c.needs_review, "created_at": c.created_at}


def _thread_dict(db, t: EmailThread) -> dict:
    company, contact = db.get(Company, t.company_id), db.get(Contact, t.contact_id) if t.contact_id else None
    nxt = db.scalar(select(FollowUpTask).where(FollowUpTask.thread_id == t.id,
                                               FollowUpTask.status.in_((FollowUpStatus.scheduled,
                                                                        FollowUpStatus.drafted)))
                    .order_by(FollowUpTask.step).limit(1))
    return {"id": str(t.id), "subject": t.subject, "status": t.status, "status_reason": t.status_reason,
            "mailbox": t.mailbox, "last_message_at": t.last_message_at, "last_inbound_at": t.last_inbound_at,
            "last_synced_at": t.last_synced_at,
            "company": {"id": str(company.id), "domain": company.domain, "display_name": company.display_name},
            "contact": None if contact is None else {"id": str(contact.id), "full_name": contact.full_name,
                                                     "title": contact.title, "email": contact.email},
            "label": _label_dict(_latest_label(db, t.id)),
            "next_follow_up": None if nxt is None else {"id": str(nxt.id), "step": nxt.step, "due_at": nxt.due_at,
                                                       "status": nxt.status,
                                                       "draft_id": str(nxt.draft_id) if nxt.draft_id else None}}


@router.get("/threads")
def list_threads(member: Member, db: DB, status_: ThreadStatus | None = Query(None, alias="status")) -> dict:
    stmt = select(EmailThread).where(EmailThread.workspace_id == member.workspace_id)
    if status_:
        stmt = stmt.where(EmailThread.status == status_)
    rows = db.scalars(stmt.order_by(EmailThread.last_message_at.desc().nulls_last()).limit(300)).all()
    counts = dict(db.execute(select(EmailThread.status, func.count()).where(
        EmailThread.workspace_id == member.workspace_id).group_by(EmailThread.status)).all())
    return {"items": [_thread_dict(db, t) for t in rows], "counts": {k.value: v for k, v in counts.items()}}


def _get_thread(db, member, thread_id) -> EmailThread:
    t = db.scalar(select(EmailThread).where(EmailThread.id == thread_id,
                                            EmailThread.workspace_id == member.workspace_id))
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return t


@router.get("/threads/{thread_id}")
def get_thread(thread_id: uuid.UUID, member: Member, db: DB) -> dict:
    t = _get_thread(db, member, thread_id)
    msgs = db.scalars(select(EmailMessage).where(EmailMessage.thread_id == t.id)
                      .order_by(EmailMessage.occurred_at)).all()
    labels: dict = {}
    for c in db.scalars(select(ReplyClassification).where(ReplyClassification.message_id.in_([m.id for m in msgs]))
                        .order_by(ReplyClassification.created_at)):
        labels.setdefault(c.message_id, []).append(_label_dict(c))
    tasks = db.scalars(select(FollowUpTask).where(FollowUpTask.thread_id == t.id).order_by(FollowUpTask.step)).all()
    return {**_thread_dict(db, t),
            "messages": [{"id": str(m.id), "direction": m.direction, "status": m.status, "from_email": m.from_email,
                          "to_email": m.to_email, "subject": m.subject, "body_text": m.body_text,
                          "occurred_at": m.occurred_at, "error": m.error,
                          "manual": m.direction == MessageDirection.outbound and m.idempotency_key is None,
                          "classifications": labels.get(m.id, [])} for m in msgs],
            "follow_ups": [{"id": str(x.id), "step": x.step, "due_at": x.due_at, "status": x.status,
                            "cancel_reason": x.cancel_reason, "error": x.error,
                            "draft_id": str(x.draft_id) if x.draft_id else None} for x in tasks]}


class LabelIn(BaseModel):
    label: ReplyLabel
    note: str = Field(min_length=3, max_length=500)


@router.post("/threads/{thread_id}/label")
def relabel(thread_id: uuid.UUID, body: LabelIn, member: Operator, db: DB,
            ctx: RequestContext = Depends(request_context)) -> dict:
    """A person corrects the label of the latest reply; the label's fixed actions run again.
    An opt-out already recorded stays: suppression is never lifted by a relabel."""
    t = db.scalar(select(EmailThread).where(EmailThread.id == thread_id,
                                            EmailThread.workspace_id == member.workspace_id).with_for_update())
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    msg = db.scalar(select(EmailMessage).where(EmailMessage.thread_id == t.id,
                                               EmailMessage.direction == MessageDirection.inbound)
                    .order_by(EmailMessage.occurred_at.desc()).limit(1))
    if msg is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no reply to label yet.")
    if t.status in (ThreadStatus.opted_out, ThreadStatus.bounced) and body.label not in (ReplyLabel.opt_out,
                                                                                         ReplyLabel.bounce):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This contact opted out or bounced. That cannot be undone from here; outreach stays "
                            "stopped.")
    apply(db, t, msg, Decision(body.label, 1.0, f"Set by a reviewer: {body.note}", "human"),
          user_id=member.user_id, ctx=ctx)
    db.commit()
    return get_thread(thread_id, member, db)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/threads/{thread_id}/close")
def close_thread(thread_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
                 ctx: RequestContext = Depends(request_context)) -> dict:
    t = _get_thread(db, member, thread_id)
    n = cancel_follow_ups(db, t.id, f"Closed: {body.reason}")
    before = t.status
    if t.status not in (ThreadStatus.opted_out, ThreadStatus.bounced):
        t.status = ThreadStatus.closed
    t.status_reason = body.reason
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="thread.closed",
                 entity_type="email_thread", entity_id=t.id, before={"status": before.value},
                 after={"reason": body.reason, "cancelled_follow_ups": n}, ctx=ctx)
    db.commit()
    return get_thread(thread_id, member, db)


# ---------------------------------------------------------------- follow-ups
@router.get("/follow-ups")
def list_follow_ups(member: Member, db: DB, status_: FollowUpStatus | None = Query(None, alias="status")) -> dict:
    stmt = select(FollowUpTask).where(FollowUpTask.workspace_id == member.workspace_id)
    if status_:
        stmt = stmt.where(FollowUpTask.status == status_)
    rows = db.scalars(stmt.order_by(FollowUpTask.due_at).limit(500)).all()
    threads = {t.id: t for t in db.scalars(select(EmailThread).where(EmailThread.id.in_({r.thread_id for r in rows})))}
    counts = dict(db.execute(select(FollowUpTask.status, func.count()).where(
        FollowUpTask.workspace_id == member.workspace_id).group_by(FollowUpTask.status)).all())
    now = datetime.now(UTC)
    items = []
    for r in rows:
        t = threads[r.thread_id]
        company = db.get(Company, t.company_id)
        contact = db.get(Contact, t.contact_id) if t.contact_id else None
        items.append({"id": str(r.id), "step": r.step, "due_at": r.due_at, "status": r.status,
                      "overdue": r.status == FollowUpStatus.scheduled and r.due_at < now,
                      "cancel_reason": r.cancel_reason, "error": r.error,
                      "draft_id": str(r.draft_id) if r.draft_id else None,
                      "thread": {"id": str(t.id), "subject": t.subject, "status": t.status},
                      "company": {"id": str(company.id), "domain": company.domain,
                                  "display_name": company.display_name},
                      "contact": None if contact is None else {"full_name": contact.full_name,
                                                               "title": contact.title}})
    return {"items": items, "counts": {k.value: v for k, v in counts.items()}}


@router.post("/follow-ups/{task_id}/cancel")
def cancel_follow_up(task_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
                     ctx: RequestContext = Depends(request_context)) -> dict:
    t = db.scalar(select(FollowUpTask).where(FollowUpTask.id == task_id,
                                             FollowUpTask.workspace_id == member.workspace_id).with_for_update())
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Follow-up not found")
    if t.status not in (FollowUpStatus.scheduled, FollowUpStatus.drafted):
        raise HTTPException(status.HTTP_409_CONFLICT, f"This follow-up is already {t.status.value}.")
    t.status, t.cancel_reason = FollowUpStatus.cancelled, body.reason
    if t.draft_id and (d := db.get(EmailDraft, t.draft_id)) and d.status.value != "sent":
        d.status, d.rejected_reason = "rejected", f"Follow-up cancelled: {body.reason}"
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="follow_up.cancelled",
                 entity_type="follow_up_task", entity_id=t.id, after={"reason": body.reason}, ctx=ctx)
    db.commit()
    return {"id": str(t.id), "status": t.status}
