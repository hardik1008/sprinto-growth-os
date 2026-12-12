"""Agent 12, reply intelligence.

Rules run first and decide the unambiguous cases (bounces, auto-replies, explicit opt-outs). The model classifies
the rest and must quote the reply verbatim; quotes are checked in code. Actions are fixed per label and applied in
code. An opt-out is always honoured at once — from a rule, the model or a person — and is never undone by a later
relabel. Anything unclear or low-confidence goes to a person and pauses follow-ups.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ActorType,
    Company,
    CompanyStatus,
    Contact,
    EmailMessage,
    EmailStatus,
    EmailThread,
    FollowUpStatus,
    FollowUpTask,
    MeetingProposal,
    ProposalStatus,
    ReplyClassification,
    ReplyLabel,
    SuppressionReason,
    ThreadStatus,
    UsageRecord,
    Workspace,
)
from app.services.audit import RequestContext, record_audit
from app.services.crm.outbox import emit
from app.services.outreach.common import cancel_follow_ups, suppress, working_day_at
from app.services.research.pipeline import UNTRUSTED_RULES

MIN_CONFIDENCE = 0.6
BOUNCE_FROM = re.compile(r"^(?:mailer-daemon|postmaster)@", re.IGNORECASE)
BOUNCE_SUBJECT = re.compile(r"delivery status notification|undeliverable|mail delivery (?:failed|failure|subsystem)|"
                            r"returned mail|failure notice|address not found", re.IGNORECASE)
OOO = re.compile(r"out of (?:the )?office|\bOOO\b|on (?:annual |parental |maternity |paternity )?leave|"
                 r"on vacation|on holiday|away from (?:the office|my desk)|limited access to (?:my )?email",
                 re.IGNORECASE)
AUTO_SUBJECT = re.compile(r"^(?:automatic reply|auto(?:matic)?[- ]?reply|autoreply|auto-response)", re.IGNORECASE)
OPT_OUT = re.compile(
    r"\bunsubscribe\b|\bremove me\b|take me off|\bopt(?:-| )?out\b|stop (?:emailing|contacting|sending|messaging)|"
    r"(?:do not|don't|dont|never) (?:contact|email|e-mail|message|write to) (?:me|us)|"
    r"no (?:more|further) (?:emails|messages|contact)|not interested,? (?:please )?(?:stop|remove)",
    re.IGNORECASE)
SHORT_NO = re.compile(r"^\s*(?:no,? thanks?(?: you)?|no thank you|not interested|stop|remove)\W*$", re.IGNORECASE)
QUOTE_START = re.compile(r"^(?:On .{5,200} wrote:|-{2,}\s*Original Message|From: .+|Sent from my )", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")


def new_text(body: str) -> str:
    """The reply without the quoted history below it."""
    out = []
    for line in body.splitlines():
        if QUOTE_START.match(line.strip()):
            break
        if line.lstrip().startswith(">"):
            continue
        out.append(line)
    return "\n".join(out).strip()


@dataclass
class Decision:
    label: ReplyLabel
    confidence: float
    rationale: str
    classifier: str
    evidence: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    model: str | None = None
    needs_review: bool = False


def rule_classify(msg: EmailMessage, text: str) -> Decision | None:
    h = msg.headers or {}
    if BOUNCE_FROM.match(msg.from_email) or (BOUNCE_SUBJECT.search(msg.subject) and h.get("x-failed-recipients")):
        return Decision(ReplyLabel.bounce, 1.0, "Delivery failure notice from the mail system", "rule")
    auto = (h.get("auto-submitted", "no").lower() not in ("", "no") or "x-autoreply" in h or "x-autorespond" in h
            or h.get("precedence", "").lower() in ("auto_reply", "bulk", "junk") or AUTO_SUBJECT.match(msg.subject))
    if auto:
        if OOO.search(msg.subject) or OOO.search(text):
            return Decision(ReplyLabel.out_of_office, 0.95, "Automatic out-of-office reply", "rule",
                            details={"return_date": _return_date(text)})
        return Decision(ReplyLabel.auto_reply, 0.9, "Automatic reply (no person wrote it)", "rule")
    if m := OPT_OUT.search(text):
        return Decision(ReplyLabel.opt_out, 1.0, "Explicit request to stop", "rule", evidence=[m.group()])
    if SHORT_NO.match(text):
        return Decision(ReplyLabel.opt_out, 0.95, "Short refusal; treated as a request to stop", "rule",
                        evidence=[text.strip()])
    return None


MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
DATE_PAT = re.compile(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTHS})[a-z]*|({MONTHS})[a-z]*\s+(\d{{1,2}})(?:st|nd|rd|th)?",
                      re.IGNORECASE)


def _return_date(text: str) -> str | None:
    """A return date written in the reply, if any (day + month); the year is the next occurrence."""
    m = DATE_PAT.search(text)
    if not m:
        return None
    day = int(m.group(1) or m.group(4))
    mon = (m.group(2) or m.group(3)).lower()[:3]
    month = MONTHS.split("|").index(mon) + 1
    today = datetime.now(UTC).date()
    try:
        d = date(today.year, month, day)
        if d < today - timedelta(days=7):
            d = date(today.year + 1, month, day)
    except ValueError:
        return None
    return d.isoformat()


class ReplyOut(BaseModel):
    label: Literal["interested", "meeting_request", "question", "not_now", "not_interested", "opt_out", "referral",
                   "out_of_office", "auto_reply", "unclear"]
    confidence: float
    rationale: str
    evidence_quotes: list[str]
    return_date: str | None
    referral_name: str | None
    referral_email: str | None
    proposed_times: list[str]
    accepted_slot: int | None  # 1-based index into the times we offered, only if they clearly accept one


REPLY_SYSTEM = f"""You classify a reply to a B2B sales email. You do not answer it.
{UNTRUSTED_RULES}

Labels: interested (wants to learn more) | meeting_request (asks for or agrees to a call, or proposes times) |
question (asks something before deciding) | not_now (maybe later / timing) | not_interested (declines) |
opt_out (asks not to be contacted again) | referral (points to another person) | out_of_office | auto_reply | unclear.
Quote 1–3 short phrases VERBATIM from the reply that justify the label. If they name another person, give the name
and address exactly as written. List any times they propose exactly as written. return_date as YYYY-MM-DD only if
stated. If we offered numbered times and they clearly accept exactly one, give its number as accepted_slot (else
null). confidence 0–1; use < 0.6 when the reply could reasonably mean two different things.
"""


def llm_classify(llm, msg: EmailMessage, text: str, db: Session, workspace_id,
                 offered: list[str] | None = None) -> Decision:
    times = ("\n\nTimes we offered:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(offered, 1))) if offered else ""
    res = llm.structured(system=REPLY_SYSTEM, task="reply_classification", schema=ReplyOut,
                         prompt=f"Original subject: {msg.subject}{times}\n\n<reply>\n{text[:6000]}\n</reply>")
    if res.usage:
        db.add(UsageRecord(workspace_id=workspace_id, provider=llm.key, operation=res.usage.operation,
                           units=res.usage.units, cost_usd=res.usage.cost_usd,
                           cost_is_estimate=res.usage.cost_is_estimate, status="ok" if res.ok else "error"))
    if not res.ok:
        return Decision(ReplyLabel.unclear, 0.0, f"Classifier unavailable: {res.error}", "llm", needs_review=True)
    o: ReplyOut = res.data
    norm = " ".join(text.split()).lower()
    quotes = [q for q in o.evidence_quotes if q.strip() and " ".join(q.split()).lower() in norm][:3]
    details = {k: v for k, v in {
        "return_date": o.return_date if o.return_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", o.return_date) else None,
        "referral_name": o.referral_name if o.referral_name and o.referral_name.lower() in norm else None,
        "referral_email": o.referral_email.lower() if o.referral_email and o.referral_email.lower() in norm else None,
        "proposed_times": [t for t in o.proposed_times if " ".join(t.split()).lower() in norm][:5],
        "accepted_slot": o.accepted_slot if offered and o.accepted_slot and 1 <= o.accepted_slot <= len(offered)
        and quotes else None,
    }.items() if v}
    conf = max(0.0, min(1.0, o.confidence))
    review = conf < MIN_CONFIDENCE or not quotes
    return Decision(ReplyLabel(o.label), conf, o.rationale[:1000] + ("" if quotes else " (no verifiable quote)"),
                    "llm", evidence=quotes, details=details, model=getattr(llm, "model", None), needs_review=review)


# ---------------------------------------------------------------- actions
ATTENTION = {ReplyLabel.question, ReplyLabel.referral, ReplyLabel.unclear, ReplyLabel.not_now}


def apply(db: Session, thread: EmailThread, msg: EmailMessage, d: Decision, *, user_id=None,
          ctx: RequestContext | None = None) -> ReplyClassification:
    ws = db.get(Workspace, thread.workspace_id)
    company = db.get(Company, thread.company_id)
    contact = db.get(Contact, thread.contact_id) if thread.contact_id else None
    label = d.label
    actions: list[str] = []
    # An opt-out is honoured immediately, whoever decided it and however confident.
    if label == ReplyLabel.opt_out:
        addr = contact.email if contact and contact.email else msg.from_email
        if suppress(db, ws.id, addr, SuppressionReason.unsubscribe, f"Replied: {(d.evidence or [''])[0][:200]}"):
            actions.append(f"added {addr} to the suppression list")
        thread.status = ThreadStatus.opted_out
        company.status = CompanyStatus.opted_out
        emit(db, company=company, contact=contact, kind="opted_out", key=str(thread.id))
    elif label == ReplyLabel.bounce:
        if contact and contact.email:
            contact.email_status = EmailStatus.invalid
            suppress(db, ws.id, contact.email, SuppressionReason.bounce, "Hard bounce from the mail system")
            actions.append(f"marked {contact.email} invalid and suppressed it")
        thread.status = ThreadStatus.bounced
        emit(db, company=company, contact=contact, kind="bounced", key=str(thread.id))
    elif label == ReplyLabel.out_of_office:
        back = d.details.get("return_date")
        start = datetime.fromisoformat(back).replace(tzinfo=UTC) if back else datetime.now(UTC)
        n = 0
        for t in db.scalars(select(FollowUpTask).where(FollowUpTask.thread_id == thread.id,
                                                       FollowUpTask.status == FollowUpStatus.scheduled)):
            t.due_at = max(t.due_at, working_day_at(ws, start, 1 if back else 5))
            n += 1
        actions.append(f"postponed {n} follow-up(s) until after {back or 'five days'}")
    elif label == ReplyLabel.auto_reply:
        actions.append("no change")
    elif label in (ReplyLabel.interested, ReplyLabel.meeting_request):
        thread.status = ThreadStatus.interested
        company.status = CompanyStatus.replied
        emit(db, company=company, contact=contact, kind="replied", key=str(msg.id),
             details={"label": label.value, "quote": (d.evidence or [""])[0]})
        if (idx := d.details.get("accepted_slot")) and (p := _open_proposal(db, thread)):
            p.status, p.accepted_slot = ProposalStatus.accepted, idx
            actions.append(f"they accepted {p.slots[idx - 1]['label']} — book it from the conversation")
    elif label == ReplyLabel.not_interested:
        thread.status = ThreadStatus.not_interested
        company.status = CompanyStatus.closed
        emit(db, company=company, contact=contact, kind="not_interested", key=str(msg.id),
             details={"quote": (d.evidence or [""])[0]})
    if label in ATTENTION or (d.needs_review and label not in (ReplyLabel.opt_out, ReplyLabel.bounce)):
        thread.status = ThreadStatus.needs_attention
        company.status = CompanyStatus.replied
    stop = label not in (ReplyLabel.out_of_office, ReplyLabel.auto_reply)
    if stop:
        n = cancel_follow_ups(db, thread.id, f"Reply classified as {label.value.replace('_', ' ')}")
        if n:
            actions.append(f"cancelled {n} follow-up(s)")
    thread.status_reason = f"{label.value.replace('_', ' ')}: {d.rationale[:300]}"
    c = ReplyClassification(message_id=msg.id, label=label, confidence=Decimal(str(round(d.confidence, 3))),
                            rationale=d.rationale, evidence=d.evidence, details=d.details, classifier=d.classifier,
                            model=d.model, action="; ".join(actions) or f"thread → {thread.status.value}",
                            needs_review=d.needs_review, created_by=user_id)
    db.add(c)
    record_audit(db, workspace_id=ws.id, actor_user_id=user_id,
                 actor_type=ActorType.user if user_id else ActorType.agent, action="reply.classified",
                 entity_type="email_thread", entity_id=thread.id,
                 after={"label": label.value, "classifier": d.classifier, "confidence": d.confidence,
                        "action": c.action}, ctx=ctx)
    return c


def _open_proposal(db: Session, thread: EmailThread) -> MeetingProposal | None:
    return db.scalar(select(MeetingProposal).where(
        MeetingProposal.thread_id == thread.id, MeetingProposal.status == ProposalStatus.sent,
        MeetingProposal.expires_at > datetime.now(UTC)).order_by(MeetingProposal.created_at.desc()).limit(1))


def classify_and_apply(db: Session, thread: EmailThread, msg: EmailMessage, llm) -> ReplyClassification:
    text = new_text(msg.body_text)
    d = rule_classify(msg, text)
    if d is None:
        p = _open_proposal(db, thread)
        offered = [s["label"] for s in p.slots] if p else None
        d = llm_classify(llm, msg, text, db, thread.workspace_id, offered) if llm else Decision(
            ReplyLabel.unclear, 0.0, "No language model connected: a person must read this reply", "rule",
            needs_review=True)
        # The model may miss an opt-out phrased unusually; it may never override one the rules found.
    return apply(db, thread, msg, d)


def bounced_address(msg: EmailMessage, candidates: set[str]) -> str | None:
    failed = (msg.headers or {}).get("x-failed-recipients", "").lower()
    for e in [failed.strip(), *(x.lower() for x in EMAIL.findall(msg.body_text))]:
        if e in candidates:
            return e
    return None
