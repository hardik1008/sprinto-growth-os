"""Agent 11, email execution: the only code path that sends email.

Every check runs again here, inside the send, whatever the UI showed: approval bound to the current version's
hash, recipient gate, suppression, thread state for follow-ups, the daily limit and the connected mailbox.
The outbound row (with its idempotency key and RFC Message-ID) is committed before Gmail is called, so a version
can never be sent twice; if the process dies mid-call, the mailbox sync reconciles the row by Message-ID.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.providers.google import build_mime, new_message_id
from app.models import (
    ActorType,
    Company,
    CompanyStatus,
    Contact,
    DraftKind,
    DraftStatus,
    DraftVersion,
    EmailDraft,
    EmailMessage,
    EmailThread,
    FollowUpStatus,
    FollowUpTask,
    MeetingProposal,
    MessageDirection,
    MessageStatus,
    ProposalStatus,
    ThreadStatus,
    UsageRecord,
    Workspace,
)
from app.services.audit import RequestContext, record_audit
from app.services.crm.outbox import emit
from app.services.drafting.agent import (
    active_approval,
    approval_valid,
    outreach_settings,
    recipient_gate,
)
from app.services.outreach.common import is_suppressed, start_of_today, working_day_at


class SendRefused(Exception):
    def __init__(self, message: str, *, conflict: bool = True):
        super().__init__(message)
        self.conflict = conflict  # False: the provider failed (502), not a rule


def idempotency_key(version_id) -> str:
    return hashlib.sha256(f"send:{version_id}".encode()).hexdigest()


def daily_limit(ws: Workspace) -> int:
    return int(((ws.settings or {}).get("outreach") or {}).get("daily_send_limit") or 20)


def follow_up_days(ws: Workspace) -> list[int]:
    days = ((ws.settings or {}).get("outreach") or {}).get("follow_up_days")
    return [int(d) for d in (days if days is not None else [3, 7]) if int(d) > 0][:2]


def sent_today(db: Session, ws: Workspace) -> int:
    return db.scalar(select(func.count(EmailMessage.id)).where(
        EmailMessage.workspace_id == ws.id, EmailMessage.direction == MessageDirection.outbound,
        EmailMessage.idempotency_key.is_not(None),
        EmailMessage.status.in_((MessageStatus.sent, MessageStatus.sending)),
        EmailMessage.occurred_at >= start_of_today(ws))) or 0


@dataclass
class SendCheck:
    ok: bool
    reasons: list[str] = field(default_factory=list)


def check(db: Session, draft: EmailDraft, *, mailbox: str | None) -> SendCheck:
    """Every reason this draft cannot be sent right now (empty when it can)."""
    ws = db.get(Workspace, draft.workspace_id)
    reasons: list[str] = []
    if draft.status != DraftStatus.approved:
        reasons.append("Only approved drafts can be sent" if draft.status != DraftStatus.sent else "Already sent")
    ok, why = approval_valid(db, draft)
    if not ok and draft.status == DraftStatus.approved:
        reasons.append(why)
    v = db.get(DraftVersion, draft.current_version_id) if draft.current_version_id else None
    contact = db.get(Contact, draft.contact_id)
    if v is not None and contact is not None:
        verdict, why = recipient_gate(contact, v.to_email)
        if verdict == "blocked":
            reasons.append(why)
        elif verdict == "override":
            a = active_approval(db, v.id)
            if a is None or not (a.override_reason or "").strip():
                reasons.append("The address is not verified and the approval has no recorded reason")
        if is_suppressed(db, ws.id, v.to_email):
            reasons.append("The address or its domain is on the suppression list")
    if draft.kind != DraftKind.first_touch:
        t = db.get(EmailThread, draft.thread_id) if draft.thread_id else None
        if t is None:
            reasons.append("Follow-up has no thread")
        elif draft.kind == DraftKind.scheduling:
            if t.status not in (ThreadStatus.interested, ThreadStatus.needs_attention, ThreadStatus.active):
                reasons.append(f"The thread is {t.status.value.replace('_', ' ')}: times can no longer be offered")
        elif t.status != ThreadStatus.active:
            reasons.append(f"The thread is {t.status.value.replace('_', ' ')}: follow-ups stop once they reply")
    if not mailbox:
        reasons.append("No Google mailbox is connected (Integrations → Google)")
    if sent_today(db, ws) >= daily_limit(ws):
        reasons.append(f"Daily send limit reached ({daily_limit(ws)}); it resets at midnight "
                       f"{ws.timezone}")
    return SendCheck(ok=not reasons, reasons=reasons)


def send_draft(db: Session, draft_id, mailer, *, user_id=None, ctx: RequestContext | None = None) -> EmailMessage:
    draft = db.scalar(select(EmailDraft).where(EmailDraft.id == draft_id).with_for_update())
    if draft is None:
        raise SendRefused("Draft not found")
    if mailer is None:
        raise SendRefused("No Google mailbox is connected (Integrations → Google)")
    ws = db.get(Workspace, draft.workspace_id)
    v = db.get(DraftVersion, draft.current_version_id) if draft.current_version_id else None
    key = idempotency_key(v.id) if v else None
    existing = db.scalar(select(EmailMessage).where(EmailMessage.idempotency_key == key).with_for_update()) \
        if key else None
    if existing is not None and existing.status == MessageStatus.sent:
        return existing  # idempotent: this exact version went out already
    if existing is not None and existing.status == MessageStatus.sending:
        raise SendRefused("A send of this version was interrupted and its outcome is not known yet. The mailbox sync "
                          "checks the Sent folder for it; nothing is resent until then.")
    c = check(db, draft, mailbox=mailer.account_email)
    if not c.ok:
        raise SendRefused("; ".join(c.reasons))

    o = outreach_settings(ws)
    contact = db.get(Contact, draft.contact_id)
    thread = db.get(EmailThread, draft.thread_id) if draft.thread_id else None
    earlier = list(db.scalars(select(EmailMessage).where(EmailMessage.thread_id == thread.id,
                                                        EmailMessage.rfc_message_id.is_not(None))
                              .order_by(EmailMessage.occurred_at))) if thread else []
    msg_id = new_message_id(mailer.account_email)
    msg = existing or EmailMessage(workspace_id=ws.id, direction=MessageDirection.outbound, idempotency_key=key,
                                   draft_version_id=v.id)
    msg.status, msg.error, msg.rfc_message_id = MessageStatus.sending, None, msg_id
    msg.from_email, msg.to_email, msg.subject, msg.body_text = mailer.account_email, v.to_email, v.subject, v.body_text
    msg.thread_id, msg.sent_by, msg.occurred_at = thread.id if thread else None, user_id, datetime.now(UTC)
    msg.headers = {"message-id": msg_id}
    db.add(msg)
    db.commit()  # the intent to send is durable before the provider call

    raw = build_mime(from_email=mailer.account_email, from_name=o["sender_name"], to_email=v.to_email,
                     to_name=v.to_name, subject=v.subject, body=v.body_text, message_id=msg_id,
                     in_reply_to=earlier[-1].rfc_message_id if earlier else None,
                     references=" ".join(m.rfc_message_id for m in earlier) or None,
                     unsubscribe_mailto=mailer.account_email)
    res = mailer.send(raw, thread.provider_thread_id if thread else None)
    db.add(UsageRecord(workspace_id=ws.id, provider="google", operation="gmail_send", units={"messages": 1},
                       cost_usd=None, cost_is_estimate=True, status="ok" if res.ok else "error"))
    if not res.ok:
        msg.status, msg.error = MessageStatus.failed, res.error
        record_audit(db, workspace_id=ws.id, actor_user_id=user_id, action="email.send_failed",
                     entity_type="email_draft", entity_id=draft.id, after={"error": res.error}, ctx=ctx)
        db.commit()
        raise SendRefused(f"Gmail did not send the email: {res.error}", conflict=False)

    now = datetime.now(UTC)
    msg.status, msg.provider_message_id, msg.occurred_at = MessageStatus.sent, res.data["id"], now
    if thread is None:
        thread = EmailThread(workspace_id=ws.id, company_id=draft.company_id, contact_id=contact.id,
                             campaign_id=draft.campaign_id, provider_thread_id=res.data["thread_id"] or res.data["id"],
                             mailbox=mailer.account_email, subject=v.subject[:300], status=ThreadStatus.active)
        db.add(thread)
        db.flush()
        for step, days in enumerate(follow_up_days(ws), start=1):
            db.add(FollowUpTask(workspace_id=ws.id, thread_id=thread.id, step=step,
                                due_at=working_day_at(ws, now, days), status=FollowUpStatus.scheduled))
        draft.thread_id = thread.id
        emit(db, company=db.get(Company, draft.company_id), contact=contact, kind="contacted", key=str(thread.id),
             details={"subject": v.subject, "sent_at": now.isoformat(), "to": v.to_email})
    elif draft.kind == DraftKind.scheduling:
        p = db.scalar(select(MeetingProposal).where(MeetingProposal.draft_id == draft.id))
        if p:
            p.status = ProposalStatus.sent
    else:
        task = db.scalar(select(FollowUpTask).where(FollowUpTask.draft_id == draft.id))
        if task:
            task.status = FollowUpStatus.sent
    msg.thread_id, thread.last_message_at = thread.id, now
    draft.status = DraftStatus.sent
    company = db.get(Company, draft.company_id)
    if company.status not in (CompanyStatus.replied, CompanyStatus.meeting_booked, CompanyStatus.opted_out):
        company.status = CompanyStatus.sent
    record_audit(db, workspace_id=ws.id, actor_user_id=user_id,
                 actor_type=ActorType.user if user_id else ActorType.system, action="email.sent",
                 entity_type="email_draft", entity_id=draft.id,
                 after={"version_id": str(v.id), "to": v.to_email, "content_sha256": v.content_sha256,
                        "provider_message_id": res.data["id"], "kind": draft.kind.value}, ctx=ctx)
    db.commit()
    return msg
