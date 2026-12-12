"""Agent 14, meeting scheduling.

* Offering times: free slots come from Google free/busy plus our own meetings and times already offered in other
  open proposals (so two prospects are never offered the same slot). The reply is a fixed template, not model text,
  and it still goes through Review Studio for approval like every email.
* Booking is a person's click. Just before the calendar call, the rules and the calendar are checked again for that
  exact time. The meeting row and its idempotency key are committed first; the event carries the key as a private
  property, so an interrupted booking is found again rather than duplicated.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.providers.google import GoogleError
from app.models import (
    ActorType,
    Company,
    CompanyStatus,
    Contact,
    DraftKind,
    DraftStatus,
    EmailDraft,
    EmailThread,
    Meeting,
    MeetingProposal,
    MeetingStatus,
    ProposalStatus,
    ThreadStatus,
    Workspace,
)
from app.services.audit import RequestContext, record_audit
from app.services.crm.outbox import emit
from app.services.drafting.agent import add_version, footer, outreach_settings
from app.services.outreach.common import cancel_follow_ups, is_suppressed
from app.services.scheduling.rules import (
    MeetingRules,
    format_slot,
    free_slots,
    rules_from_settings,
    slot_problems,
)

SCHEDULABLE = (ThreadStatus.interested, ThreadStatus.needs_attention, ThreadStatus.active)
PROPOSAL_DAYS = 5


class SchedulingError(Exception):
    def __init__(self, message: str, *, conflict: bool = True):
        super().__init__(message)
        self.conflict = conflict


def rules_for(ws: Workspace) -> MeetingRules:
    return rules_from_settings(ws.settings)


def _busy(db: Session, ws: Workspace, calendar, start: datetime, end: datetime, *,
          exclude_proposal=None) -> list[tuple[datetime, datetime]]:
    try:
        busy = list(calendar.freebusy(start, end, rules_for(ws).tz))
    except GoogleError as exc:
        raise SchedulingError(f"Could not read the calendar: {exc}", conflict=False) from exc
    for m in db.scalars(select(Meeting).where(Meeting.workspace_id == ws.id, Meeting.ends_at > start,
                                              Meeting.starts_at < end,
                                              Meeting.status.in_((MeetingStatus.booked, MeetingStatus.booking)))):
        busy.append((m.starts_at, m.ends_at))
    now = datetime.now(UTC)
    for p in db.scalars(select(MeetingProposal).where(
            MeetingProposal.workspace_id == ws.id, MeetingProposal.expires_at > now,
            MeetingProposal.status.in_((ProposalStatus.drafted, ProposalStatus.sent)))):
        if exclude_proposal is not None and p.id == exclude_proposal:
            continue
        busy += [(datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])) for s in p.slots]
    return busy


def available_slots(db: Session, ws: Workspace, calendar, now: datetime | None = None,
                    exclude_proposal=None) -> list[datetime]:
    now = now or datetime.now(UTC)
    rules = rules_for(ws)
    busy = _busy(db, ws, calendar, now, now + timedelta(days=rules.horizon_days + 1),
                 exclude_proposal=exclude_proposal)
    return free_slots(rules, busy, now)


def _thread_parts(db: Session, thread: EmailThread) -> tuple[Workspace, Company, Contact]:
    ws, company = db.get(Workspace, thread.workspace_id), db.get(Company, thread.company_id)
    contact = db.get(Contact, thread.contact_id) if thread.contact_id else None
    if contact is None or not contact.email:
        raise SchedulingError("This conversation has no contact address.")
    if thread.status not in SCHEDULABLE:
        raise SchedulingError(f"The conversation is {thread.status.value.replace('_', ' ')}; times cannot be offered.")
    if is_suppressed(db, ws.id, contact.email):
        raise SchedulingError("The address is on the suppression list.")
    return ws, company, contact


def propose(db: Session, thread: EmailThread, calendar, *, user_id=None, ctx: RequestContext | None = None
            ) -> EmailDraft:
    ws, company, contact = _thread_parts(db, thread)
    open_p = db.scalar(select(MeetingProposal).where(
        MeetingProposal.thread_id == thread.id, MeetingProposal.status == ProposalStatus.drafted))
    if open_p and open_p.draft_id:
        d = db.get(EmailDraft, open_p.draft_id)
        if d and d.status in (DraftStatus.needs_review, DraftStatus.approved):
            return d  # the earlier offer is still waiting for approval
    rules = rules_for(ws)
    if calendar is None:
        raise SchedulingError("No Google calendar is connected (Integrations → Google).")
    slots = available_slots(db, ws, calendar, exclude_proposal=open_p.id if open_p else None)
    if not slots:
        raise SchedulingError(f"No free {rules.minutes}-minute slot in the next {rules.horizon_days} days within "
                              f"the meeting rules.")
    o = outreach_settings(ws)
    lines = "\n".join(f"- {format_slot(s, rules)}" for s in slots)
    body = (f"Hi {contact.full_name.split()[0]},\n\nThanks for getting back to me. Would one of these times work for "
            f"a {rules.minutes}-minute call?\n\n{lines}\n\nIf none of them suits you, reply with a time that does and "
            f"I will send an invite.")
    body += ("\n\n" + footer(o)) if footer(o) else ""
    subject = thread.subject if thread.subject.lower().startswith("re:") else f"Re: {thread.subject}"
    draft = EmailDraft(workspace_id=ws.id, company_id=company.id, contact_id=contact.id, campaign_id=thread.campaign_id,
                       thread_id=thread.id, kind=DraftKind.scheduling, status=DraftStatus.needs_review,
                       brief={"slots": [s.isoformat() for s in slots]}, created_by=user_id)
    db.add(draft)
    db.flush()
    add_version(db, draft, contact=contact, subject=subject, body_text=body, claims=[], q=None, author="agent",
                note="Meeting times from the calendar (template, not model-written)", user_id=user_id)
    if open_p:
        open_p.status = ProposalStatus.cancelled
    db.add(MeetingProposal(workspace_id=ws.id, thread_id=thread.id, draft_id=draft.id, status=ProposalStatus.drafted,
                           slots=[{"start": s.isoformat(), "end": (s + rules.length).isoformat(),
                                   "label": format_slot(s, rules)} for s in slots],
                           expires_at=datetime.now(UTC) + timedelta(days=PROPOSAL_DAYS), created_by=user_id))
    record_audit(db, workspace_id=ws.id, actor_user_id=user_id, action="meeting.times_drafted",
                 entity_type="email_thread", entity_id=thread.id,
                 after={"slots": [format_slot(s, rules) for s in slots]}, ctx=ctx)
    db.commit()
    return draft


def meeting_key(thread_id, start: datetime) -> str:
    return hashlib.sha256(f"meeting:{thread_id}:{start.astimezone(UTC).isoformat()}".encode()).hexdigest()


def book(db: Session, thread: EmailThread, start: datetime, calendar, *, user_id=None,
         ctx: RequestContext | None = None) -> Meeting:
    start = start.astimezone(UTC).replace(second=0, microsecond=0)
    key = meeting_key(thread.id, start)
    existing = db.scalar(select(Meeting).where(Meeting.idempotency_key == key).with_for_update())
    if existing and existing.status == MeetingStatus.booked:
        return existing  # a repeat click books nothing new
    ws, company, contact = _thread_parts(db, thread)
    if calendar is None:
        raise SchedulingError("No Google calendar is connected (Integrations → Google).")
    rules = rules_for(ws)
    other = db.scalar(select(Meeting).where(Meeting.thread_id == thread.id, Meeting.status == MeetingStatus.booked,
                                            Meeting.starts_at > datetime.now(UTC)))
    if other:
        raise SchedulingError("A call is already booked for this conversation; cancel it first to rebook.")
    if existing and existing.status == MeetingStatus.booking:
        found = _find(calendar, key)
        if found:
            return _booked(db, existing, found, thread, company, contact, ws, user_id, ctx)
    end = start + rules.length
    busy = _busy(db, ws, calendar, start - timedelta(hours=2), end + timedelta(hours=2))
    if existing:
        busy = [b for b in busy if b != (existing.starts_at, existing.ends_at)]
    # the slot we offered this prospect is not a conflict with itself
    proposal = db.scalar(select(MeetingProposal).where(MeetingProposal.thread_id == thread.id,
                                                       MeetingProposal.status.in_((ProposalStatus.sent,
                                                                                   ProposalStatus.accepted)))
                         .order_by(MeetingProposal.created_at.desc()).limit(1))
    if proposal:
        busy = [b for b in busy if not any(b == (datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"]))
                                           for s in proposal.slots)]
    problems = slot_problems(start, rules, busy, datetime.now(UTC))
    if problems:
        raise SchedulingError("; ".join(problems))

    m = existing or Meeting(workspace_id=ws.id, thread_id=thread.id, company_id=company.id, contact_id=contact.id,
                            idempotency_key=key)
    m.starts_at, m.ends_at, m.timezone, m.attendee_email = start, end, rules.tz, contact.email
    m.status, m.error, m.booked_by = MeetingStatus.booking, None, user_id
    m.proposal_id = proposal.id if proposal else None
    db.add(m)
    db.commit()

    o = outreach_settings(ws)
    event = {
        "summary": f"{company.display_name or company.domain} × {o['sender_company']}: intro call",
        "description": f"{rules.minutes}-minute introductory call with {contact.full_name} ({contact.title}).",
        "start": {"dateTime": start.astimezone(rules.zone).isoformat(), "timeZone": rules.tz},
        "end": {"dateTime": end.astimezone(rules.zone).isoformat(), "timeZone": rules.tz},
        "attendees": [{"email": contact.email, "displayName": contact.full_name}],
        "extendedProperties": {"private": {"sgos_key": key}},
        "reminders": {"useDefault": True},
    }
    try:
        created = calendar.insert_event(event, request_id=key[:32])
    except GoogleError as exc:
        found = _find(calendar, key) if exc.retryable else None
        if found is None:
            m.status, m.error = MeetingStatus.failed, str(exc)
            db.commit()
            raise SchedulingError(f"Google Calendar did not create the event: {exc}", conflict=False) from exc
        created = found
    return _booked(db, m, created, thread, company, contact, ws, user_id, ctx)


def _find(calendar, key: str) -> dict | None:
    try:
        return calendar.find_event(key)
    except GoogleError:
        return None


def _booked(db, m: Meeting, ev: dict, thread, company, contact, ws, user_id, ctx) -> Meeting:
    m.status, m.provider_event_id = MeetingStatus.booked, ev.get("id")
    m.meet_link, m.html_link = ev.get("hangoutLink"), ev.get("htmlLink")
    thread.status, thread.status_reason = ThreadStatus.meeting_booked, f"Intro call booked for {m.starts_at.isoformat()}"
    company.status = CompanyStatus.meeting_booked
    if m.proposal_id and (p := db.get(MeetingProposal, m.proposal_id)):
        p.status = ProposalStatus.accepted
    cancel_follow_ups(db, thread.id, "Meeting booked")
    emit(db, company=company, contact=contact, kind="meeting_booked", key=m.idempotency_key,
         details={"starts_at": m.starts_at.isoformat(), "timezone": m.timezone, "meet_link": m.meet_link})
    record_audit(db, workspace_id=ws.id, actor_user_id=user_id, actor_type=ActorType.user if user_id else ActorType.system,
                 action="meeting.booked", entity_type="meeting", entity_id=m.id,
                 after={"starts_at": m.starts_at.isoformat(), "attendee": m.attendee_email,
                        "event_id": m.provider_event_id}, ctx=ctx)
    db.commit()
    return m


def cancel(db: Session, m: Meeting, reason: str, calendar, *, user_id=None, ctx: RequestContext | None = None) -> None:
    if m.status != MeetingStatus.booked:
        raise SchedulingError(f"This meeting is {m.status.value}.")
    if m.provider_event_id:
        if calendar is None:
            raise SchedulingError("Connect the Google calendar to cancel the event (it would stay in the calendar).")
        try:
            calendar.delete_event(m.provider_event_id)
        except GoogleError as exc:
            if exc.status not in (404, 410):  # already gone is fine
                raise SchedulingError(f"Google Calendar did not cancel the event: {exc}", conflict=False) from exc
    m.status, m.cancel_reason = MeetingStatus.cancelled, reason
    thread = db.get(EmailThread, m.thread_id) if m.thread_id else None
    company = db.get(Company, m.company_id)
    if thread and thread.status == ThreadStatus.meeting_booked:
        thread.status, thread.status_reason = ThreadStatus.interested, f"Meeting cancelled: {reason}"
    if company.status == CompanyStatus.meeting_booked:
        company.status = CompanyStatus.replied
    emit(db, company=company, contact=db.get(Contact, m.contact_id) if m.contact_id else None,
         kind="meeting_cancelled", key=f"{m.id}:cancel", details={"reason": reason})
    record_audit(db, workspace_id=m.workspace_id, actor_user_id=user_id, action="meeting.cancelled",
                 entity_type="meeting", entity_id=m.id, after={"reason": reason}, ctx=ctx)
    db.commit()


def check_responses(db: Session, workspace_id, calendar) -> int:
    """Records the attendee's answer to upcoming invitations; a decline hands the conversation back to a person."""
    n = 0
    for m in db.scalars(select(Meeting).where(Meeting.workspace_id == workspace_id,
                                              Meeting.status == MeetingStatus.booked,
                                              Meeting.starts_at > datetime.now(UTC))):
        try:
            ev = calendar.get_event(m.provider_event_id)
        except GoogleError:
            continue
        att = next((a for a in ev.get("attendees", []) if a.get("email", "").lower() == m.attendee_email.lower()), {})
        resp = att.get("responseStatus")
        if resp and resp != m.attendee_response:
            m.attendee_response = resp
            n += 1
            if resp == "declined":
                m.status = MeetingStatus.declined
                thread = db.get(EmailThread, m.thread_id) if m.thread_id else None
                if thread:
                    thread.status, thread.status_reason = ThreadStatus.needs_attention, "The invitation was declined"
                company = db.get(Company, m.company_id)
                emit(db, company=company, contact=db.get(Contact, m.contact_id) if m.contact_id else None,
                     kind="meeting_declined", key=f"{m.id}:declined")
    db.commit()
    return n
