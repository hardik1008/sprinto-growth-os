"""Mailbox sync: new messages in our threads, bounces, and sends whose outcome was not recorded."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.providers.google import GoogleError, MailMessage
from app.models import (
    DraftStatus,
    DraftVersion,
    EmailDraft,
    EmailMessage,
    EmailThread,
    MessageDirection,
    MessageStatus,
    ThreadStatus,
)
from app.services.outreach.replies import (
    Decision,
    ReplyLabel,
    apply,
    bounced_address,
    classify_and_apply,
)

OPEN = (ThreadStatus.active, ThreadStatus.needs_attention, ThreadStatus.interested, ThreadStatus.meeting_booked)
LOOKBACK_DAYS = 60
UNKNOWN_AFTER = timedelta(minutes=2)


@dataclass
class SyncStats:
    threads: int = 0
    inbound: int = 0
    outbound_seen: int = 0
    bounces: int = 0
    reconciled: int = 0
    invitation_updates: int = 0
    errors: list[str] = field(default_factory=list)


def _occurred(m: MailMessage) -> datetime:
    if m.internal_ms:
        return datetime.fromtimestamp(m.internal_ms / 1000, tz=UTC)
    return m.date.astimezone(UTC) if m.date else datetime.now(UTC)


def _store(db: Session, thread: EmailThread | None, m: MailMessage, direction: MessageDirection) -> EmailMessage:
    msg = EmailMessage(workspace_id=thread.workspace_id if thread else None, thread_id=thread.id if thread else None,
                       direction=direction,
                       status=MessageStatus.received if direction == MessageDirection.inbound else MessageStatus.sent,
                       provider_message_id=m.id, rfc_message_id=m.rfc_message_id, from_email=m.from_email,
                       to_email=m.to[:1000], subject=m.subject[:500], body_text=m.body_text, headers=m.headers,
                       occurred_at=_occurred(m))
    db.add(msg)
    db.flush()
    return msg


def reconcile_unknown(db: Session, workspace_id, mailer, stats: SyncStats) -> None:
    """A send interrupted between our commit and Gmail's answer is looked up in the mailbox by its Message-ID."""
    cutoff = datetime.now(UTC) - UNKNOWN_AFTER
    for msg in db.scalars(select(EmailMessage).where(
            EmailMessage.workspace_id == workspace_id, EmailMessage.status == MessageStatus.sending,
            EmailMessage.occurred_at < cutoff).with_for_update(skip_locked=True)):
        ids = mailer.search(f"rfc822msgid:{msg.rfc_message_id.strip('<>')}", max_results=1)
        if not ids:
            msg.status, msg.error = MessageStatus.failed, "Not found in the mailbox: it was not sent. Safe to send again."
        else:
            found = mailer.get_message(ids[0])
            msg.status, msg.provider_message_id = MessageStatus.sent, found.id
            v = db.get(DraftVersion, msg.draft_version_id) if msg.draft_version_id else None
            draft = db.get(EmailDraft, v.draft_id) if v else None
            if draft and draft.thread_id is None:
                t = EmailThread(workspace_id=workspace_id, company_id=draft.company_id, contact_id=draft.contact_id,
                                campaign_id=draft.campaign_id, provider_thread_id=found.thread_id,
                                mailbox=mailer.account_email, subject=v.subject[:300], status=ThreadStatus.active,
                                last_message_at=_occurred(found))
                db.add(t)
                db.flush()
                draft.thread_id, msg.thread_id = t.id, t.id
            if draft:
                draft.status = DraftStatus.sent
        stats.reconciled += 1


def sync_workspace(db: Session, workspace_id, mailer, llm) -> SyncStats:
    stats = SyncStats()
    try:
        reconcile_unknown(db, workspace_id, mailer, stats)
        db.commit()
    except GoogleError as exc:
        db.rollback()
        stats.errors.append(f"Reconcile: {exc}")
    since = datetime.now(UTC) - timedelta(days=LOOKBACK_DAYS)
    threads = list(db.scalars(select(EmailThread).where(
        EmailThread.workspace_id == workspace_id, EmailThread.status.in_(OPEN),
        EmailThread.last_message_at >= since)))
    for thread in threads:
        try:
            msgs = mailer.get_thread(thread.provider_thread_id)
        except GoogleError as exc:
            stats.errors.append(f"{thread.subject[:60]}: {exc}")
            continue
        stats.threads += 1
        known = set(db.scalars(select(EmailMessage.provider_message_id).where(EmailMessage.thread_id == thread.id)))
        for m in sorted(msgs, key=_occurred):
            if m.id in known:
                continue
            ours = m.from_email == thread.mailbox.lower() or "SENT" in m.label_ids
            # A send whose row exists under its Message-ID (e.g. reconciled) is not new.
            if ours and m.rfc_message_id and db.scalar(select(EmailMessage.id).where(
                    EmailMessage.rfc_message_id == m.rfc_message_id)):
                continue
            msg = _store(db, thread, m, MessageDirection.outbound if ours else MessageDirection.inbound)
            thread.last_message_at = max(thread.last_message_at or msg.occurred_at, msg.occurred_at)
            if ours:
                stats.outbound_seen += 1  # written by a person directly in Gmail: recorded, not classified
                continue
            thread.last_inbound_at = msg.occurred_at
            stats.inbound += 1
            classify_and_apply(db, thread, msg, llm)
        thread.last_synced_at = datetime.now(UTC)
        db.commit()
    try:
        from app.services.scheduling.service import check_responses

        stats.invitation_updates = check_responses(db, workspace_id, mailer)
    except GoogleError as exc:
        db.rollback()
        stats.errors.append(f"Invitation responses: {exc}")
    try:
        _bounces(db, workspace_id, mailer, stats)
        db.commit()
    except GoogleError as exc:
        db.rollback()
        stats.errors.append(f"Bounce check: {exc}")
    return stats


def _bounces(db: Session, workspace_id, mailer, stats: SyncStats) -> None:
    """Delivery failures arrive in their own thread; match them to our outbound messages by address."""
    recent = {m.to_email.lower(): m for m in db.scalars(select(EmailMessage).where(
        EmailMessage.workspace_id == workspace_id, EmailMessage.direction == MessageDirection.outbound,
        EmailMessage.status == MessageStatus.sent,
        EmailMessage.occurred_at >= datetime.now(UTC) - timedelta(days=14)))}
    if not recent:
        return
    for mid in mailer.search("from:(mailer-daemon OR postmaster) newer_than:14d", max_results=25):
        if db.scalar(select(EmailMessage.id).where(EmailMessage.provider_message_id == mid)):
            continue
        m = mailer.get_message(mid)
        addr = bounced_address(_as_row(m), set(recent))
        if addr is None:
            continue
        out = recent[addr]
        thread = db.get(EmailThread, out.thread_id) if out.thread_id else None
        if thread is None:
            continue
        msg = _store(db, thread, m, MessageDirection.inbound)
        apply(db, thread, msg, Decision(ReplyLabel.bounce, 1.0, f"Delivery to {addr} failed", "rule"))
        stats.bounces += 1


def _as_row(m: MailMessage) -> EmailMessage:
    return EmailMessage(from_email=m.from_email, subject=m.subject, body_text=m.body_text, headers=m.headers)
