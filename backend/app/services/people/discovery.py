"""Decision-maker discovery (Agent 6) and email discovery/verification (Agent 7).

Flow:
  1. reuse the readable pages of the company's latest research run, and probe leadership/team pages
  2. web search for named leaders (if a search provider is connected); results are stored as 0.30 snippets
  3. the language model lists people with a verbatim excerpt showing name and title — code checks every excerpt,
     checks that the name and title really appear in it, and drops people not tied to the target company
  4. code scores each person (docs/07 §3) and picks the primary contact and alternatives
  5. for the primary contact only (credits are scarce), the configured email finders and verifier run in order

Nobody is invented: if no person is found, the company is marked `contact_not_found`. Email addresses come only from
a provider and are never guessed from name patterns.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.integrations.base import ProviderResult
from app.models import (
    ActorType,
    AgentRun,
    Company,
    CompanyEvidence,
    CompanyStatus,
    Contact,
    ContactRank,
    ContactVerification,
    EmailStatus,
    IcpAssessment,
    ResearchDocument,
    RunStatus,
    Suppression,
    UsageRecord,
)
from app.services.audit import RunRecorder, record_audit
from app.services.research import evidence as ev
from app.services.research.pipeline import (
    DECISION_STATUS,
    UNTRUSTED_RULES,
    ResearchFailed,
    _Ctx,
    _norm_url,
    _store_fetch,
    _usage,
)
from app.services.research.sources import RELIABILITY, classify
from app.services.scoring.contact import (
    CONTACT_RUBRIC_VERSION,
    DEPARTED,
    Candidate,
    SourceRef,
    rank_contacts,
    score_contact,
    size_band,
)

AGENT = "decision_makers"
LEADERSHIP_PATHS = ("/team", "/leadership", "/about-us", "/about", "/company", "/our-team", "/management")
SOURCE_CHARS = 10_000
BATCH_CHARS = 36_000
PEOPLE_DOC_HINTS = ("team", "leader", "about", "company", "management", "founder", "people", "press", "news")


class PersonOut(BaseModel):
    source_ref: str
    full_name: str
    title: str
    excerpt: str
    left_company: bool
    linkedin_url: str | None


class PeopleOut(BaseModel):
    people: list[PersonOut]


PEOPLE_SYSTEM = f"""You find named people who work at ONE target company, for B2B sales research.
{UNTRUSTED_RULES}

Rules:
- List people who are leaders, founders, executives, or who work in engineering, IT, security, risk or compliance at
  the target company. Ignore customers, investors, partners, authors of quotes from other companies and namesakes.
- `excerpt` MUST be copied character-for-character from the source (10–300 characters) and MUST contain both the
  person's name and their job title as written there. Code rejects excerpts that are not found verbatim.
- `title` is the job title exactly as the source states it. Never infer or upgrade a title.
- `left_company` is true if the source says they are former/ex-/previously at the company or have moved on.
- `linkedin_url` only if that exact public URL appears in the source; otherwise null.
- If a source names nobody, return nothing for it. Returning no people is a valid answer.
"""


@dataclass
class PeopleDeps:
    llm: Any
    search: Any
    fetcher: Any
    email_finders: list = field(default_factory=list)
    email_verifier: Any = None


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-z]+", ev.normalize(name)) if len(t) > 1]


def _title_words(title: str) -> list[str]:
    stop = {"of", "and", "the", "at", "for", "&"}
    return [t for t in re.findall(r"[a-z]+", ev.normalize(title)) if t not in stop]


def _excerpt_supports(name: str, title: str, excerpt: str) -> bool:
    text = ev.normalize(excerpt)
    names = _name_tokens(name)
    if len(names) < 2 or not all(t in text for t in names):
        return False
    words = _title_words(title)
    return bool(words) and sum(w in text for w in words) * 2 >= len(words)


def _about_target(doc: ResearchDocument, excerpt: str, company: Company) -> bool:
    if doc.source_category in ("official_page", "official_announcement", "official_careers"):
        return True
    root = company.domain.split(".")[0].lower()
    hay = ev.normalize(f"{doc.title or ''} {excerpt}")
    names = {root}
    if company.display_name:
        names.add(ev.normalize(company.display_name))
    return any(n and n in hay for n in names)


def _probe_leadership(ctx: _Ctx, known_urls: set[str], home: str) -> None:
    budget = 3
    pages = []
    for path in LEADERSHIP_PATHS:
        url = home.rstrip("/") + path
        if budget <= 0:
            break
        if _norm_url(url) in known_urls or _norm_url(url) in ctx.fetched_urls:
            continue
        budget -= 1
        doc, content = _store_fetch(ctx, url, origin="site_crawl", linked_from_official=True)
        pages.append({"url": url, "ok": content is not None, "error": doc.error})
    ctx.rec.event("step", f"Probed {len(pages)} leadership pages", {"pages": pages})
    ctx.db.commit()


def _search_people(ctx: _Ctx, name: str) -> None:
    search = ctx.deps.search
    if search is None:
        ctx.rec.event("warning", "No search provider connected — looking for people on the company's own site only")
        return
    d = ctx.company.domain
    queries = [
        f'"{name}" {d} CTO OR CISO OR "Head of Security" OR "Head of Compliance" OR "VP Engineering" OR founder',
        f'site:linkedin.com/in "{name}" CTO OR CISO OR "VP Engineering" OR "Head of Security" OR founder',
    ]
    summary = []
    for q in queries:
        res: ProviderResult = search.search(q, max_results=8)
        _usage(ctx, search.key, res.usage, res.ok)
        if not res.ok:
            summary.append({"query": q, "error": res.error})
            continue
        kept = 0
        for hit in res.data or []:
            text = f"{hit.title}\n{hit.snippet}".strip()
            if len(text) < 30 or _norm_url(hit.url) in ctx.fetched_urls:
                continue
            ctx.fetched_urls.add(_norm_url(hit.url))
            category = classify(hit.url, d)
            category = category if category.startswith("official") else "search_snippet"
            doc = ResearchDocument(
                company_id=ctx.company.id, run_id=ctx.run.id, url=hit.url[:2048], final_url=hit.url[:2048],
                title=hit.title[:500] or None, source_category=category, reliability=RELIABILITY[category],
                origin="search", search_query=q, fetch_method="search_snippet", body_text=text,
                published_at=ev.parse_claim_date(hit.published_at))
            ctx.db.add(doc)
            ctx.docs.append(doc)
            kept += 1
        summary.append({"query": q, "results": len(res.data or []), "kept": kept})
    ctx.rec.event("step", f"Ran {len(queries)} people searches via {search.key}", {"searches": summary})
    ctx.db.commit()


def _batches(docs: list[ResearchDocument]) -> list[list[ResearchDocument]]:
    out, cur, size = [], [], 0
    for d in docs:
        n = min(len(d.body_text or ""), SOURCE_CHARS)
        if cur and size + n > BATCH_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(d)
        size += n
    return out + ([cur] if cur else [])


def _extract_people(ctx: _Ctx, docs: list[ResearchDocument]) -> list[Candidate]:
    by_name: dict[str, Candidate] = {}
    linkedin: dict[str, str] = {}
    rejected: list[dict] = []
    failures: list[str] = []
    batches = _batches(docs)
    for batch in batches:
        refs = {f"S{i + 1}": d for i, d in enumerate(batch)}
        blocks = "\n\n".join(f'<source ref="{r}" url="{d.final_url or d.url}" category="{d.source_category}">\n'
                             f"{(d.body_text or '')[:SOURCE_CHARS]}\n</source>" for r, d in refs.items())
        name = ctx.company.display_name or ctx.company.domain
        prompt = f"Target company: {name} (website domain {ctx.company.domain}).\n\n{blocks}"
        res: ProviderResult = ctx.deps.llm.structured(system=PEOPLE_SYSTEM, prompt=prompt, schema=PeopleOut,
                                                      task="people_extraction")
        _usage(ctx, ctx.deps.llm.key, res.usage, res.ok)
        if not res.ok:
            failures.append(res.error or "unknown error")
            continue
        for p in res.data.people:
            doc = refs.get(p.source_ref)
            if doc is None:
                continue
            full_name = " ".join(p.full_name.split())[:200]
            title = " ".join(p.title.split())[:300]
            why = None
            if not ev.verify_excerpt(p.excerpt, doc.body_text or ""):
                why = "excerpt not found verbatim in the source"
            elif not _excerpt_supports(full_name, title, p.excerpt):
                why = "excerpt does not show this name and title"
            elif not _about_target(doc, p.excerpt, ctx.company):
                why = "source does not tie the person to the target company"
            if why:
                rejected.append({"name": full_name, "title": title, "reason": why})
                continue
            key = " ".join(_name_tokens(full_name))
            src = SourceRef(category=doc.source_category, reliability=Decimal(doc.reliability),
                            retrieved_at=doc.retrieved_at or datetime.now(UTC), published_at=doc.published_at,
                            excerpt=p.excerpt[:500], document_id=doc.id, url=doc.final_url or doc.url)
            departed = p.left_company or bool(DEPARTED.search(p.excerpt))
            cand = by_name.get(key)
            if cand is None:
                by_name[key] = Candidate(full_name=full_name, title=title, sources=[src], departed=departed)
            else:
                cand.sources.append(src)
                cand.departed = cand.departed or departed
                # The title from an official page wins over third-party wording.
                if src.category.startswith("official") and not any(
                        s.category.startswith("official") for s in cand.sources[:-1]):
                    cand.title = title
            url = (p.linkedin_url or "").strip()
            if url.startswith("https://") and "linkedin.com/in/" in url and url in (doc.body_text or "") + (doc.url or ""):
                linkedin[key] = url[:500]
            elif "linkedin.com/in/" in (doc.url or "") and doc.source_category == "search_snippet":
                linkedin.setdefault(key, doc.url[:500])
    if failures and len(failures) == len(batches):
        raise ResearchFailed(f"People extraction failed: {failures[0]}")
    for key, cand in by_name.items():
        cand.linkedin_url = linkedin.get(key)
    ctx.rec.event("step", f"Found {len(by_name)} people; {len(rejected)} mentions rejected",
                  {"rejected": rejected[:20], "batch_failures": failures})
    return list(by_name.values())


# ---------------------------------------------------------------- email (Agent 7)
def _suppressed(db: Session, workspace_id: uuid.UUID, email: str | None, domain: str) -> bool:
    conds = [Suppression.domain == domain]
    if email:
        from app.services.outreach.common import address_keys

        conds.append(Suppression.email.in_(address_keys(email)))
    return db.scalar(select(Suppression.id).where(Suppression.workspace_id == workspace_id, or_(*conds))) is not None


def find_email(db: Session, contact: Contact, company: Company, finders: list, verifier, run=None) -> str:
    """Run the finder chain, then the verifier. Returns a short human summary. Never guesses an address."""
    workspace_id = contact.workspace_id
    now = datetime.now(UTC)
    if _suppressed(db, workspace_id, contact.email, company.domain):
        contact.email_status = EmailStatus.suppressed
        contact.email_checked_at = now
        return "Company or address is on the suppression list — not searched"
    if not finders:
        return "No email finder connected"

    def log(provider, op, res: ProviderResult, data=None):
        if res.usage and run is not None:
            db.add(UsageRecord(workspace_id=workspace_id, provider=provider, operation=res.usage.operation,
                               units=res.usage.units, cost_usd=res.usage.cost_usd,
                               cost_is_estimate=res.usage.cost_is_estimate, status="ok" if res.ok else "error",
                               run_id=run.id))
        db.add(ContactVerification(contact_id=contact.id, provider=provider, operation=op,
                                   email=data.email if data else None, raw_status=data.raw_status if data else None,
                                   mapped_status=EmailStatus(data.status) if data and data.status else None,
                                   checks=data.checks if data else {}, error=None if res.ok else res.error))

    found = None
    errors = []
    for f in finders:
        res = f.find(full_name=contact.full_name, domain=company.domain)
        log(f.key, "find", res, res.data if res.ok else None)
        if not res.ok:
            errors.append(f"{f.key}: {res.error}")
            continue
        if res.data and res.data.email:
            found = (f.key, res.data)
            break
    if found is None:
        contact.email_checked_at = now
        if errors and len(errors) == len(finders):
            contact.email_status = EmailStatus.unknown if contact.email else EmailStatus.not_searched
            return "Email search failed: " + "; ".join(errors)[:400]
        contact.email, contact.email_status, contact.email_source = None, EmailStatus.not_found, None
        return "No address found by " + ", ".join(f.key for f in finders)
    provider, data = found
    email = data.email.lower()
    if not email.endswith("@" + company.domain) and not email.split("@")[-1].endswith("." + company.domain):
        contact.email_status = EmailStatus.not_found
        contact.email_checked_at = now
        return f"{provider} returned an address outside {company.domain} — not used"
    clash = db.scalar(select(Contact.id).where(Contact.workspace_id == workspace_id, Contact.is_current,
                                               Contact.id != contact.id, Contact.email == email))
    if clash:
        contact.email_status = EmailStatus.unknown
        contact.email_checked_at = now
        return f"{provider} returned {email}, which already belongs to another contact — not used"
    status = data.status or "unknown"
    if verifier is not None:
        vres = verifier.verify(email)
        log(verifier.key, "verify", vres, vres.data if vres.ok else None)
        if vres.ok and vres.data:
            status = vres.data.status or "unknown"
        else:
            status = "unknown"
    if _suppressed(db, workspace_id, email, company.domain):
        status = "suppressed"
    contact.email, contact.email_status, contact.email_source = email, EmailStatus(status), provider
    contact.email_checked_at = now
    return f"{email} — {status.replace('_', ' ')} ({provider}{' + ' + verifier.key + ' verifier' if verifier else ''})"


# ---------------------------------------------------------------- run
def _latest_assessment(db: Session, company_id: uuid.UUID) -> IcpAssessment | None:
    return db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company_id)
                     .order_by(IcpAssessment.version.desc()).limit(1))


def run_people_discovery(db: Session, run_id: uuid.UUID, deps: PeopleDeps) -> None:
    run = db.get(AgentRun, run_id)
    if run is None or run.status not in (RunStatus.queued, RunStatus.running):
        return
    company = db.get(Company, run.subject_id)
    rec = RunRecorder.resume(db, run)
    if company is None:
        rec.fail("Company no longer exists")
        db.commit()
        return
    assessment = _latest_assessment(db, company.id)
    previous_status = company.status
    run.status = RunStatus.running
    run.started_at = datetime.now(UTC)
    company.status = CompanyStatus.discovering_contacts
    rec.event("step", f"Looking for decision-makers at {company.domain}")
    db.commit()
    ctx = _Ctx(db=db, run=run, company=company, rec=rec, deps=deps)
    try:
        old_docs = []
        if assessment and assessment.run_id:
            old_docs = list(db.scalars(select(ResearchDocument).where(
                ResearchDocument.run_id == assessment.run_id, ResearchDocument.body_text.is_not(None))))
        known = {_norm_url(d.final_url or d.url) for d in old_docs}
        home = next((d.final_url for d in old_docs if d.origin == "site_crawl" and d.final_url), None) \
            or company.website_url
        home = "{0.scheme}://{0.netloc}".format(urlsplit(home))
        _probe_leadership(ctx, known, home)
        _search_people(ctx, company.display_name or company.domain.split(".")[0])
        relevant_old = [d for d in old_docs if d.source_category.startswith("official")
                        and any(h in (d.final_url or d.url).lower() or h in (d.title or "").lower()
                                for h in PEOPLE_DOC_HINTS)]
        relevant_old += [d for d in old_docs if d.source_category in ("reputable_publication", "company_database")]
        docs = [d for d in ctx.docs if d.body_text] + relevant_old
        candidates = _extract_people(ctx, docs) if docs else []

        excerpts = []
        org_anchor = None
        if assessment:
            row = next((c for c in assessment.criteria if c["key"] == "org_scale"), None)
            if row and row.get("status") == "known":
                org_anchor = row.get("anchor_id")
                excerpts = [e.excerpt for e in db.scalars(select(CompanyEvidence).where(
                    CompanyEvidence.id.in_([uuid.UUID(i) for i in row.get("evidence_ids", [])])))]
        band = size_band(org_anchor, excerpts)
        scored = [(c, score_contact(c, band)) for c in candidates]
        ranked = rank_contacts(scored)

        # Keep earlier email results for the same person so credits are not spent twice.
        previous = {" ".join(re.findall(r"[a-z]+", ev.normalize(c.full_name))): c for c in db.scalars(
            select(Contact).where(Contact.company_id == company.id, Contact.is_current))}
        db.execute(update(Contact).where(Contact.company_id == company.id, Contact.is_current)
                   .values(is_current=False))
        db.flush()
        rows: list[Contact] = []
        for cand, rank, reason in ranked:
            cs = next(s for c, s in scored if c is cand)
            prev = previous.get(" ".join(re.findall(r"[a-z]+", ev.normalize(cand.full_name))))
            contact = Contact(
                workspace_id=company.workspace_id, company_id=company.id, run_id=run.id, full_name=cand.full_name,
                title=cand.title, role_category=cs.role_category, seniority=cs.seniority,
                sources=[{"document_id": str(s.document_id) if s.document_id else None, "url": s.url,
                          "category": s.category, "reliability": float(s.reliability), "excerpt": s.excerpt,
                          "published_at": s.published_at.isoformat() if s.published_at else None,
                          "retrieved_at": s.retrieved_at.isoformat()} for s in cand.sources],
                linkedin_url=cand.linkedin_url, score=cs.total, score_breakdown=cs.breakdown,
                rank=ContactRank(rank), rank_reason=reason, is_current=True,
                email=prev.email if prev else None,
                email_status=prev.email_status if prev else EmailStatus.not_searched,
                email_source=prev.email_source if prev else None,
                email_checked_at=prev.email_checked_at if prev else None,
            )
            db.add(contact)
            rows.append(contact)
        db.flush()
        primary = next((c for c in rows if c.rank == ContactRank.primary), None)
        email_note = None
        if primary and primary.email_status in (EmailStatus.not_searched, EmailStatus.unknown):
            email_note = find_email(db, primary, company, deps.email_finders, deps.email_verifier, run=run)
            rec.event("step", f"Email for {primary.full_name}: {email_note}")
        if primary is None:
            company.status = CompanyStatus.contact_not_found
        else:
            company.status = (DECISION_STATUS[assessment.decision.value] if assessment else previous_status)
        output = {"people": len(rows), "primary": primary.full_name if primary else None,
                  "alternatives": sum(1 for c in rows if c.rank == ContactRank.alternative),
                  "email_status": primary.email_status.value if primary else None, "rubric": CONTACT_RUBRIC_VERSION}
        msg = (f"Primary contact: {primary.full_name}, {primary.title} ({primary.score} / 100)" if primary
               else "No decision-maker found with enough evidence")
        rec.succeed(output, message=msg)
        record_audit(db, workspace_id=company.workspace_id, actor_type=ActorType.agent,
                     action="company.contacts_discovered", entity_type="company", entity_id=company.id, after=output)
        db.commit()
    except ResearchFailed as exc:
        db.rollback()
        _fail(db, run_id, str(exc), previous_status)
    except Exception as exc:
        db.rollback()
        _fail(db, run_id, f"Unexpected error during contact discovery ({type(exc).__name__})", previous_status)
        raise


def _fail(db: Session, run_id: uuid.UUID, message: str, previous_status: CompanyStatus) -> None:
    run = db.get(AgentRun, run_id)
    if run is None:
        return
    company = db.get(Company, run.subject_id)
    RunRecorder.resume(db, run).fail(message)
    if company is not None and company.status == CompanyStatus.discovering_contacts:
        company.status = previous_status
    db.commit()
