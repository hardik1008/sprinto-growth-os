"""Data retention and erasure.

* `purge` runs daily (Celery beat). It drops the full text of fetched research pages after
  `RETENTION_RESEARCH_TEXT_DAYS` (the verified evidence excerpts stay, so scores remain traceable), deletes provider
  usage rows after `RETENTION_USAGE_DAYS`, and run-timeline events of finished runs after `RETENTION_RUN_EVENTS_DAYS`.
  Audit logs are append-only and kept.
* `erase_contact` handles a person's request to be forgotten. Their name, address, profile link and sources are
  removed from the contact, and from every draft, message, reply classification, meeting and pending CRM event about
  them. The address stays on the suppression list so they are never contacted again; that is the one thing kept, and
  only to honour their request.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    AgentRun,
    AgentRunEvent,
    Contact,
    CrmEvent,
    CrmEventStatus,
    DraftVersion,
    EmailDraft,
    EmailMessage,
    EmailStatus,
    EmailThread,
    LearningExample,
    Meeting,
    ReplyClassification,
    ResearchDocument,
    RunStatus,
    Suppression,
    SuppressionReason,
    ThreadStatus,
    UsageRecord,
)

ERASED = "[erased]"


@dataclass
class PurgeStats:
    research_texts: int = 0
    usage_rows: int = 0
    run_events: int = 0


def purge(db: Session, now: datetime | None = None) -> PurgeStats:
    s = get_settings()
    now = now or datetime.now(UTC)
    stats = PurgeStats()
    if s.retention_research_text_days > 0:
        cutoff = now - timedelta(days=s.retention_research_text_days)
        stats.research_texts = db.execute(
            update(ResearchDocument).where(ResearchDocument.retrieved_at < cutoff, ResearchDocument.body_text.is_not(None))
            .values(body_text=None)).rowcount
    if s.retention_usage_days > 0:
        cutoff = now - timedelta(days=s.retention_usage_days)
        stats.usage_rows = db.execute(delete(UsageRecord).where(UsageRecord.created_at < cutoff)).rowcount
    if s.retention_run_events_days > 0:
        cutoff = now - timedelta(days=s.retention_run_events_days)
        finished = select(AgentRun.id).where(AgentRun.status.in_((RunStatus.succeeded, RunStatus.failed, RunStatus.cancelled)))
        stats.run_events = db.execute(delete(AgentRunEvent).where(AgentRunEvent.created_at < cutoff,
                                                                  AgentRunEvent.run_id.in_(finished))).rowcount
    db.commit()
    return stats


@dataclass
class ErasureStats:
    drafts: int = 0
    versions: int = 0
    messages: int = 0
    classifications: int = 0
    meetings: int = 0
    crm_events: int = 0
    learning_examples: int = 0
    suppressed: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def erase_contact(db: Session, contact: Contact, reason: str) -> ErasureStats:
    from app.services.outreach.common import cancel_follow_ups, hashed_address, suppress

    st = ErasureStats()
    ws = contact.workspace_id
    address = (contact.email or "").strip().lower()
    if address:
        # Keep only a hash of the address on the suppression list: it still blocks them, but no longer names them.
        hashed = hashed_address(address)
        db.execute(update(Suppression).where(Suppression.workspace_id == ws, Suppression.email == address)
                   .values(email=hashed, note="Erased on request"))
        suppress(db, ws, hashed, SuppressionReason.manual, "Erased on request")  # no-op if the row was just hashed
        st.suppressed = True

    draft_ids = list(db.scalars(select(EmailDraft.id).where(EmailDraft.contact_id == contact.id)))
    st.drafts = len(draft_ids)
    db.execute(text("SET LOCAL sgos.erasure = 'on'"))  # the only path allowed to touch a draft version
    st.versions = db.execute(update(DraftVersion).where(DraftVersion.contact_id == contact.id).values(
        to_email=None, to_name=ERASED, subject=ERASED, body_text=ERASED, claims=[], note=None)).rowcount
    db.execute(text("SET LOCAL sgos.erasure = 'off'"))
    if draft_ids:
        st.learning_examples = db.execute(delete(LearningExample).where(
            LearningExample.draft_id.in_(draft_ids))).rowcount
        db.execute(update(EmailDraft).where(EmailDraft.id.in_(draft_ids)).values(brief={}))

    threads = db.scalars(select(EmailThread).where(EmailThread.contact_id == contact.id)).all()
    tids = [t.id for t in threads]
    for t in threads:
        cancel_follow_ups(db, t.id, "Contact erased")
        t.subject = ERASED
        if t.status not in (ThreadStatus.opted_out, ThreadStatus.bounced):
            t.status = ThreadStatus.closed
        t.status_reason = "Personal data erased on request"
    if tids:
        msg_ids = list(db.scalars(select(EmailMessage.id).where(EmailMessage.thread_id.in_(tids))))
        st.messages = db.execute(update(EmailMessage).where(EmailMessage.id.in_(msg_ids)).values(
            subject=ERASED, body_text=ERASED, headers={})).rowcount
        if address:
            db.execute(update(EmailMessage).where(EmailMessage.id.in_(msg_ids), EmailMessage.from_email == address)
                       .values(from_email=ERASED))
            db.execute(update(EmailMessage).where(EmailMessage.id.in_(msg_ids), EmailMessage.to_email.ilike(f"%{address}%"))
                       .values(to_email=ERASED))
        if msg_ids:
            st.classifications = db.execute(update(ReplyClassification).where(
                ReplyClassification.message_id.in_(msg_ids)).values(evidence=[], rationale=ERASED, details={})).rowcount
    st.meetings = db.execute(update(Meeting).where(Meeting.contact_id == contact.id).values(
        attendee_email=ERASED)).rowcount
    for e in db.scalars(select(CrmEvent).where(CrmEvent.contact_id == contact.id)):
        e.payload = {"event": e.payload.get("event"), "company": e.payload.get("company", {}), "erased": True}
        if e.status in (CrmEventStatus.pending, CrmEventStatus.failed):
            e.status, e.last_error = CrmEventStatus.skipped, "Contact erased before delivery"
        st.crm_events += 1

    contact.full_name, contact.email, contact.linkedin_url = ERASED, None, None
    contact.sources, contact.email_status, contact.email_source = [], EmailStatus.not_searched, None
    contact.is_current, contact.rank_reason = False, f"Erased on request: {reason[:200]}"
    db.flush()
    return st


def erase_workspace_contact(db: Session, workspace_id: uuid.UUID, contact_id: uuid.UUID) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == workspace_id)
                     .with_for_update())
