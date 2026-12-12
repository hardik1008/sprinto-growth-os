"""Personalisation (Agent 8), drafting (Agent 9) and the review actions behind Agent 10.

* The brief is built in code from verified evidence: drafting may use only those hooks.
* The model writes subject, greeting and message and lists every claim with the evidence (E#) or approved Sprinto
  statement (P#) it rests on. Code then evaluates the draft; a separate judge call scores four dimensions.
* Below the target (90) or with a hard failure, the draft is regenerated at most twice with the failures fed back,
  then handed to a person with everything shown. Every attempt is kept as an immutable version.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.base import ProviderResult
from app.models import (
    ActorType,
    AgentRun,
    Approval,
    Company,
    CompanyEvidence,
    Contact,
    DraftStatus,
    DraftVersion,
    EmailDraft,
    IcpAssessment,
    IntentAssessment,
    ProductClaim,
    ResearchDocument,
    RunStatus,
    UsageRecord,
    Workspace,
)
from app.services.audit import RunRecorder, record_audit
from app.services.drafting.quality import (
    QUALITY_VERSION,
    DraftUnderTest,
    JudgeVerdict,
    QualityResult,
    content_hash,
    evaluate,
)
from app.services.research.pipeline import UNTRUSTED_RULES

AGENT = "drafting"
DRAFT_PROMPT_VERSION = "draft-v1"
MAX_ATTEMPTS = 3  # the first draft plus two automatic regenerations
HOOK_TAGS = ("compliance_urgency", "audit_timeline", "security_hiring", "enterprise_exposure",
             "international_expansion", "growth_signals", "growth_stage", "industry")
TRIGGER_TAGS = {
    "explicit_requirement": ("compliance_urgency",), "audit_preparation": ("audit_timeline", "compliance_urgency"),
    "security_hiring": ("security_hiring",), "enterprise_activity": ("enterprise_exposure",),
    "international_expansion": ("international_expansion",), "funding_trigger": ("growth_stage", "growth_signals"),
}
ROLE_ANGLE = {
    "security_owner": "They own security and compliance: speak to the workload of audits and keeping controls current.",
    "technology_leader": "They lead engineering: speak to compliance work pulling engineers away from the product.",
    "founder_ceo": "They run the company: speak to compliance as a blocker or enabler of enterprise deals.",
    "adjacent": "They run IT/infrastructure: speak to evidence collection and access reviews.",
}


class DraftingBlocked(Exception):
    pass


# ---------------------------------------------------------------- settings
def outreach_settings(ws: Workspace) -> dict[str, str]:
    o = (ws.settings or {}).get("outreach", {})
    return {
        "sender_name": (o.get("sender_name") or "").strip(),
        "sender_title": (o.get("sender_title") or "").strip(),
        "sender_company": (o.get("sender_company") or "Sprinto").strip(),
        "signature": (o.get("signature") or "").strip(),
        "opt_out_line": (o.get("opt_out_line") or "").strip(),
        "meeting_minutes": str(o.get("meeting_minutes") or 30),
    }


def footer(o: dict[str, str]) -> str:
    sig = o["signature"] or "\n".join(x for x in (o["sender_name"], o["sender_title"], o["sender_company"]) if x)
    return "\n\n".join(x for x in (sig, o["opt_out_line"]) if x)


def drafting_block_reason(db: Session, ws: Workspace) -> str | None:
    o = outreach_settings(ws)
    if not o["sender_name"]:
        return "Set the sender's name in Settings → Outreach before drafting."
    has_claims = db.scalar(select(ProductClaim.id).where(ProductClaim.workspace_id == ws.id, ProductClaim.active)
                           .limit(1))
    if not has_claims:
        return ("Add at least one approved Sprinto statement in Settings → Approved claims. Drafts may only "
                "describe Sprinto with statements you have approved; none are invented.")
    return None


# ---------------------------------------------------------------- brief (Agent 8)
def build_brief(db: Session, company: Company, contact: Contact) -> dict[str, Any]:
    icp = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id)
                    .order_by(IcpAssessment.version.desc()).limit(1))
    intent = db.scalar(select(IntentAssessment).where(IntentAssessment.company_id == company.id)
                       .order_by(IntentAssessment.version.desc()).limit(1))
    if icp is None or icp.run_id is None:
        raise DraftingBlocked("Research this company first: drafts are built only from its verified evidence.")
    items = db.scalars(select(CompanyEvidence).where(
        CompanyEvidence.run_id == icp.run_id, CompanyEvidence.duplicate_of.is_(None),
        CompanyEvidence.verbatim_verified.is_(True), CompanyEvidence.claim_type == "fact",
        CompanyEvidence.confidence >= Decimal("0.5"))).all()
    trigger = intent.top_trigger if intent else None
    preferred = set(TRIGGER_TAGS.get(trigger or "", ()))
    # Evidence the intent assessment cited for its strongest signal comes first.
    trigger_ids = set()
    if intent and trigger:
        sig = next((s for s in intent.signals if s["key"] == trigger), None)
        trigger_ids = set(sig.get("evidence_ids", [])) if sig else set()

    def rank(e: CompanyEvidence):
        return (str(e.id) not in trigger_ids, not (set(e.criterion_tags) & preferred),
                -(float(e.confidence)), e.freshness_days if e.freshness_days is not None else 9999)

    usable = sorted([e for e in items if set(e.criterion_tags) & set(HOOK_TAGS)], key=rank)[:6]
    docs = {d.id: d for d in db.scalars(select(ResearchDocument).where(
        ResearchDocument.id.in_([e.document_id for e in usable])))} if usable else {}
    hooks = [{
        "ref": f"E{i + 1}", "evidence_id": str(e.id), "claim": e.claim, "excerpt": e.excerpt,
        "tags": e.criterion_tags, "published_at": e.published_at.isoformat() if e.published_at else None,
        "source_url": (docs[e.document_id].final_url or docs[e.document_id].url) if e.document_id in docs else None,
    } for i, e in enumerate(usable)]
    if not hooks:
        raise DraftingBlocked("No verified, company-specific evidence suitable for personalisation was found. "
                              "A generic email would not meet the bar, so none is drafted.")
    return {"company": company.display_name or company.domain, "domain": company.domain,
            "contact": {"id": str(contact.id), "name": contact.full_name, "title": contact.title,
                        "role_category": contact.role_category},
            "angle": ROLE_ANGLE.get(contact.role_category, "Speak to why compliance matters for them now."),
            "top_trigger": trigger, "intent_band": intent.band if intent else None, "hooks": hooks}


# ---------------------------------------------------------------- model I/O
class ClaimOut(BaseModel):
    text: str
    refs: list[str]


class DraftOut(BaseModel):
    subject: str
    greeting_name: str
    message: str
    claims: list[ClaimOut]


class JudgeOut(BaseModel):
    personalisation: Literal["specific_evidence_role", "specific_not_role", "light", "generic"]
    problem_relevance: Literal["documented_trigger_to_pain", "plausible_link", "none"]
    positioning: Literal["one_approved_point", "approved_multiple_points", "none_or_unapproved"]
    opening: Literal["about_them_specific", "about_them_generic", "about_us", "cliche"]
    unsupported_claim_indexes: list[int]
    unapproved_product_statements: list[str]
    implies_prior_contact: bool
    notes: str


DRAFT_SYSTEM = f"""You write a short first-touch B2B email for a sales team at Sprinto (compliance automation).
{UNTRUSTED_RULES}

Hard rules:
- Use ONLY the hooks (E#) and approved Sprinto statements (P#) given. Do not add facts, numbers, customer names,
  results or product capabilities that are not in them. Never imply a past conversation, a meeting, or that you saw
  private activity. Never assume their compliance status beyond what the evidence says.
- The first sentence is about THEM (a specific hook), not about us. No clichés ("hope this finds you well", "my name
  is", "reaching out"). No exclamation marks, no hype words.
- Connect one documented situation to one compliance pain, then ONE approved Sprinto point.
- End with exactly one short question asking for a call of the stated length (at most 20 words). No other questions.
- 50–120 words in `message`, plain text, short paragraphs. Start the message with "Hi <first name>,". Do not add a
  signature or sign-off name — it is appended automatically.
- `claims`: list every factual statement in the email (about them or about Sprinto) with the refs it rests on.
"""

FOLLOWUP_SYSTEM = f"""You write a short follow-up to a B2B email from Sprinto (compliance automation) that has had no reply.
{UNTRUSTED_RULES}

Hard rules:
- Use ONLY the hooks (E#) and approved Sprinto statements (P#) given. Do not add facts, numbers, customer names,
  results or product capabilities that are not in them. Never claim they read, opened or forwarded the earlier email.
- Add ONE new reason to talk, preferably from a hook the earlier email did not use. Do not repeat its sentences.
- You may refer briefly to the earlier note ("my note last week"); do not apologise or guilt them.
- If this is the final follow-up, say so plainly and make it easy to say no.
- 25–90 words in `message`, plain text. Start with "Hi <first name>,". End with exactly one short question about a
  call of the stated length. No signature — it is appended automatically.
- `claims`: list every factual statement with the refs it rests on.
"""

JUDGE_SYSTEM = f"""You review a sales email against a rubric. You do not rewrite it.
{UNTRUSTED_RULES}

Choose one anchor for each dimension:
- personalisation: specific_evidence_role (specific to this company's evidence AND this person's role) |
  specific_not_role | light | generic
- problem_relevance: documented_trigger_to_pain (a documented situation connected to a compliance pain) |
  plausible_link | none
- positioning: one_approved_point (uses only approved statements, one clear value point) | approved_multiple_points |
  none_or_unapproved
- opening: about_them_specific | about_them_generic | about_us | cliche
Also report: indexes (0-based) of listed claims NOT supported by their cited source text; any statement about
Sprinto that is not in the approved list; whether the email implies a prior conversation or private knowledge.
"""


def _log_usage(db: Session, workspace_id, run_id, provider: str, res: ProviderResult) -> None:
    if res.usage:
        db.add(UsageRecord(workspace_id=workspace_id, provider=provider, operation=res.usage.operation,
                           units=res.usage.units, cost_usd=res.usage.cost_usd,
                           cost_is_estimate=res.usage.cost_is_estimate, status="ok" if res.ok else "error",
                           run_id=run_id))


def _claims_ctx(db: Session, workspace_id) -> tuple[dict[str, str], list[ProductClaim]]:
    rows = db.scalars(select(ProductClaim).where(ProductClaim.workspace_id == workspace_id, ProductClaim.active)
                      .order_by(ProductClaim.created_at)).all()
    return {f"P{i + 1}": f"{p.title}: {p.statement}" for i, p in enumerate(rows)}, list(rows)


def _evidence_ctx(brief: dict) -> dict[str, str]:
    return {h["ref"]: f"{h['claim']} — \"{h['excerpt']}\"" for h in brief.get("hooks", [])}


def _other_bodies(db: Session, draft: EmailDraft) -> list[str]:
    if draft.campaign_id is None:
        return []
    rows = db.execute(select(DraftVersion.body_text).join(EmailDraft, EmailDraft.current_version_id == DraftVersion.id)
                      .where(EmailDraft.campaign_id == draft.campaign_id, EmailDraft.company_id != draft.company_id,
                             EmailDraft.kind == draft.kind)).scalars().all()
    return list(rows)


def strip_footer(body: str, ws: Workspace) -> str:
    f = footer(outreach_settings(ws))
    return body[: -len(f)].rstrip() if f and body.rstrip().endswith(f) else body


@dataclass
class EvalContext:
    evidence: dict[str, str]
    product_claims: dict[str, str]
    positioning_texts: list[str]
    others: list[str]
    previous: list[str] = field(default_factory=list)  # follow-ups: our earlier messages in the thread

    @property
    def follow_up(self) -> bool:
        return bool(self.previous)


def _eval_ctx(db: Session, draft: EmailDraft) -> EvalContext:
    pc, rows = _claims_ctx(db, draft.workspace_id)
    return EvalContext(evidence=_evidence_ctx(draft.brief), product_claims=pc,
                       positioning_texts=[r.statement for r in rows], others=_other_bodies(db, draft),
                       previous=[p["body"] for p in draft.brief.get("previous", [])])


def judge_draft(llm, ec: EvalContext, contact: Contact, subject: str, message: str, claims: list[dict],
                db: Session, workspace_id, run_id) -> tuple[JudgeVerdict | None, str | None]:
    claim_lines = "\n".join(f"{i}. {c['text']} [refs: {', '.join(c.get('refs', []))}]" for i, c in enumerate(claims))
    prompt = (f"Recipient: {contact.full_name}, {contact.title}\n\n<evidence>\n"
              + "\n".join(f"{k}: {v}" for k, v in ec.evidence.items())
              + "\n</evidence>\n\n# Approved Sprinto statements\n"
              + "\n".join(f"{k}: {v}" for k, v in ec.product_claims.items())
              + (("\n\n# Earlier emails we sent in this thread (referring to them is NOT a prior conversation)\n"
                  + "\n---\n".join(ec.previous)) if ec.previous else "")
              + f"\n\n# Email\nSubject: {subject}\n\n{message}\n\n# Listed claims\n{claim_lines or '(none)'}")
    res: ProviderResult = llm.structured(system=JUDGE_SYSTEM, prompt=prompt, schema=JudgeOut, task="draft_judge")
    _log_usage(db, workspace_id, run_id, llm.key, res)
    if not res.ok:
        return None, res.error
    j: JudgeOut = res.data
    return JudgeVerdict(j.personalisation, j.problem_relevance, j.positioning, j.opening, j.unsupported_claim_indexes,
                        j.unapproved_product_statements, j.implies_prior_contact, j.notes), None


def evaluate_message(ec: EvalContext, contact: Contact, to_email: str | None, subject: str, message: str,
                     claims: list[dict], judge: JudgeVerdict | None) -> QualityResult:
    return evaluate(DraftUnderTest(
        to_email=to_email, contact_email=contact.email, contact_first_name=contact.full_name.split()[0],
        subject=subject, body=message, claims=claims, evidence=ec.evidence, product_claims=ec.product_claims,
        other_drafts=ec.others, positioning_texts=ec.positioning_texts, previous_bodies=ec.previous,
        min_words=25 if ec.follow_up else 50, max_words=90 if ec.follow_up else 120), judge)


def _next_version_no(db: Session, draft_id) -> int:
    return (db.scalar(select(func.max(DraftVersion.version_no)).where(DraftVersion.draft_id == draft_id)) or 0) + 1


def add_version(db: Session, draft: EmailDraft, *, contact: Contact, subject: str, body_text: str, claims: list,
                q: QualityResult | None, author: str, model: str | None = None, note: str | None = None,
                user_id=None, judge_error: str | None = None, rule_ids: list[str] | None = None) -> DraftVersion:
    v = DraftVersion(
        draft_id=draft.id, version_no=_next_version_no(db, draft.id), contact_id=contact.id, to_email=contact.email,
        to_name=contact.full_name, subject=subject.strip()[:300], body_text=body_text,
        content_sha256=content_hash(contact.email, subject.strip()[:300], body_text), author=author, claims=claims,
        quality_score=q.score if q else None, quality_breakdown=q.breakdown if q else [],
        hard_failures=q.hard_failures if q else [], model=model,
        prompt_version=f"{DRAFT_PROMPT_VERSION}/{QUALITY_VERSION}",
        note=(note or "") + (f" Judge unavailable: {judge_error}" if judge_error else "") or None,
        parent_version_id=draft.current_version_id, created_by=user_id, learning_rule_ids=rule_ids or [])
    db.add(v)
    db.flush()
    draft.current_version_id = v.id
    return v


# ---------------------------------------------------------------- generation (Agent 9)
def generate(db: Session, draft: EmailDraft, llm, *, run: AgentRun | None, rec: RunRecorder | None,
             instruction: str | None = None, rules: list[str] | None = None) -> DraftVersion:
    ws = db.get(Workspace, draft.workspace_id)
    o = outreach_settings(ws)
    contact = db.get(Contact, draft.contact_id)
    ec = _eval_ctx(db, draft)
    brief = draft.brief
    rule_ids: list[str] = []
    if rules is None:  # the workspace's active learning rules, recorded on every version written with them
        from app.services.learning import active_rules

        active = active_rules(db, draft.workspace_id)
        rules, rule_ids = [r.body for r in active], [str(r.id) for r in active]
    feedback = instruction or ""
    best: DraftVersion | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        prompt = (
            f"Recipient: {contact.full_name}, {contact.title} at {brief['company']}\n"
            f"Angle for this role: {brief['angle']}\n"
            f"Sender: {o['sender_name']}{', ' + o['sender_title'] if o['sender_title'] else ''}, {o['sender_company']}\n"
            f"Meeting length to ask for: {o['meeting_minutes']} minutes\n\n"
            f"<evidence>\n" + "\n".join(f"{k}: {v}" for k, v in ec.evidence.items()) + "\n</evidence>\n\n"
            "# Approved Sprinto statements (the only things you may say about Sprinto)\n"
            + "\n".join(f"{k}: {v}" for k, v in ec.product_claims.items())
            + ("\n\n# Team writing rules (approved by the Growth Lead)\n" + "\n".join(f"- {r}" for r in rules)
               if rules else "")
            + (("\n\n# Earlier emails we sent in this thread, no reply yet"
                + (" (this is the FINAL follow-up)" if brief.get("final") else "") + "\n"
                + "\n---\n".join(f"Subject: {p['subject']}\n{p['body']}" for p in brief.get("previous", [])))
               if ec.follow_up else "")
            + (f"\n\n# Fix these problems from the previous attempt / reviewer instruction\n{feedback}" if feedback else "")
        )
        res: ProviderResult = llm.structured(system=FOLLOWUP_SYSTEM if ec.follow_up else DRAFT_SYSTEM, prompt=prompt,
                                             schema=DraftOut, task="email_followup" if ec.follow_up else "email_draft")
        _log_usage(db, draft.workspace_id, run.id if run else None, llm.key, res)
        if not res.ok:
            if best is not None:
                break
            raise DraftingBlocked(f"Drafting failed: {res.error}")
        out: DraftOut = res.data
        if ec.follow_up:  # follow-ups stay in the thread under the original subject
            out.subject = brief["subject"]
        claims = [{"text": c.text[:500], "refs": [r.strip() for r in c.refs][:6]} for c in out.claims][:12]
        message = out.message.strip()
        verdict, jerr = judge_draft(llm, ec, contact, out.subject, message, claims, db, draft.workspace_id,
                                    run.id if run else None)
        q = evaluate_message(ec, contact, contact.email, out.subject, message, claims, verdict)
        body = message + ("\n\n" + footer(o) if footer(o) else "")
        best = add_version(db, draft, contact=contact, subject=out.subject, body_text=body, claims=claims, q=q,
                           author="agent", model=getattr(llm, "model", None), judge_error=jerr, rule_ids=rule_ids,
                           note=f"Attempt {attempt}" + (f"; instruction: {instruction[:300]}" if instruction else ""))
        if rec:
            rec.event("step", f"Draft attempt {attempt}: quality {q.score} / 100, "
                              f"{len(q.hard_failures)} hard failure(s)",
                      {"failures": q.hard_failures, "version": best.version_no})
        db.commit()
        if q.passes:
            break
        feedback = "\n".join(f"- {f['detail']}" for f in q.hard_failures) + "\n" + "\n".join(
            f"- {r['label']}: {r['reason']} ({r['score']}/{r['max']})" for r in q.breakdown
            if r["score"] is not None and r["score"] < r["max"])
    return best  # type: ignore[return-value]


def run_drafting(db: Session, run_id: uuid.UUID, llm, rules: list[str] | None = None) -> None:
    run = db.get(AgentRun, run_id)
    if run is None or run.status not in (RunStatus.queued, RunStatus.running):
        return
    draft = db.get(EmailDraft, uuid.UUID(run.input["draft_id"]))
    rec = RunRecorder.resume(db, run)
    run.status, run.started_at = RunStatus.running, datetime.now(UTC)
    draft.status = DraftStatus.generating
    db.commit()
    try:
        if not draft.brief:
            draft.brief = build_brief(db, db.get(Company, draft.company_id), db.get(Contact, draft.contact_id))
            rec.event("step", f"Personalisation brief: {len(draft.brief['hooks'])} evidence hooks",
                      {"top_trigger": draft.brief.get("top_trigger"), "hooks": [h["claim"] for h in draft.brief["hooks"]]})
            db.commit()
        v = generate(db, draft, llm, run=run, rec=rec, instruction=run.input.get("instruction"), rules=rules)
        draft.status, draft.error = DraftStatus.needs_review, None
        rec.succeed({"version": v.version_no, "quality": float(v.quality_score or 0),
                     "hard_failures": len(v.hard_failures)},
                    message=f"Draft v{v.version_no} ready for review: quality {v.quality_score} / 100"
                            + (f", {len(v.hard_failures)} hard failure(s)" if v.hard_failures else ""))
        record_audit(db, workspace_id=draft.workspace_id, actor_type=ActorType.agent, action="draft.generated",
                     entity_type="email_draft", entity_id=draft.id, after={"version": v.version_no})
        db.commit()
    except DraftingBlocked as exc:
        db.rollback()
        draft = db.get(EmailDraft, draft.id)
        draft.status = DraftStatus.needs_review if draft.current_version_id else DraftStatus.failed
        draft.error = str(exc)
        RunRecorder.resume(db, db.get(AgentRun, run_id)).fail(str(exc))
        db.commit()


# ---------------------------------------------------------------- approval state (Agent 10)
SENDABLE = {"verified"}
NEEDS_OVERRIDE = {"catch_all", "risky", "unknown"}


def active_approval(db: Session, version_id) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.draft_version_id == version_id, Approval.revoked_at.is_(None)))


def approval_valid(db: Session, draft: EmailDraft) -> tuple[bool, str]:
    """Checked again at send time: an approval counts only for the current version and its exact content."""
    if draft.current_version_id is None:
        return False, "No draft version"
    v = db.get(DraftVersion, draft.current_version_id)
    a = active_approval(db, v.id)
    if a is None:
        older = db.scalar(select(Approval.id).join(DraftVersion, DraftVersion.id == Approval.draft_version_id)
                          .where(DraftVersion.draft_id == draft.id, Approval.revoked_at.is_(None)).limit(1))
        return False, "Approval invalidated by an edit — approve the current version" if older else "Not approved"
    if a.content_sha256 != v.content_sha256 or content_hash(v.to_email, v.subject, v.body_text) != v.content_sha256:
        return False, "Content no longer matches the approved hash"
    return True, "Approved"


def recipient_gate(contact: Contact, to_email: str | None) -> tuple[str, str]:
    """Returns (verdict, reason): ok | override | blocked."""
    st = contact.email_status.value
    if not to_email or contact.email != to_email:
        return "blocked", "The draft's address is not the contact's current address"
    if st in SENDABLE:
        return "ok", "Verified by the email provider"
    if st in NEEDS_OVERRIDE:
        return "override", f"Recipient address is {st.replace('_', ' ')} — approve only with a recorded reason"
    return "blocked", f"Recipient address is {st.replace('_', ' ')} — it cannot be approved"

