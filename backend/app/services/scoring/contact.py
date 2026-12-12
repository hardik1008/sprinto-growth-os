"""Decision-maker scoring (docs/07-scoring-rubrics.md §3), fully deterministic.

The language model only finds people and quotes where it read them. Everything here — role category, seniority,
the six criteria, the rank — is plain code over the job title, the source and the company's size band.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

CONTACT_RUBRIC_VERSION = "contact-v1"
PRIMARY_MIN = Decimal(60)
ALTERNATIVE_MIN = Decimal(50)
MIN_OWNERSHIP = 15  # someone with no link to security/compliance (CMO, CFO, COO) is never chosen, however senior
OFFICIAL = ("official_page", "official_announcement", "official_careers")


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE)


# Order matters: the first matching category wins.
SECURITY_OWNER = _rx("ciso", "chief (?:information )?security officer", "chief trust officer", "chief compliance officer",
                     r"(?:head|vp|vice president|director|lead|manager)(?:,\s*|\s+of\s+|\s+)(?:information security|"
                     r"infosec|security|grc|governance,? risk|compliance|trust|risk)",
                     r"(?:security|grc|compliance|trust) (?:lead|head|director|manager|officer)",
                     "data protection officer", "dpo")
CTO = _rx("cto", "chief technology officer", "chief technical officer", "chief information officer", "cio",
          r"vp,? (?:of )?engineering", r"vice president,? (?:of )?engineering", r"head of engineering",
          r"(?:svp|evp) (?:of )?engineering", "chief product (?:and|&) technology officer")
FOUNDER_CEO = _rx("founder", "co-?founder", "cofundador", "cofundadora", "fundador", "ceo", "chief executive officer",
                  "managing director", "president", "director ejecutivo")
ADJACENT = _rx("it", "devops", "infrastructure", "platform", "sre", "site reliability", "cloud", "engineering",
               "technology", "tecnolog[ií]a")

C_LEVEL = re.compile(r"\b(?:c[a-z]{1,2}o|chief [a-z ]+officer|founder|co-?founder|cofundador[a]?|president|"
                     r"managing director|director ejecutivo)\b", re.IGNORECASE)
VP = _rx("vp", "vice president", "svp", "evp")
HEAD_DIRECTOR = _rx("head", "director", "lead")
MANAGER = _rx("manager")
DEPARTED = re.compile(r"\b(?:former(?:ly)?|ex-|previously|left|until 20\d\d|alumn)", re.IGNORECASE)


def role_category(title: str) -> str:
    if SECURITY_OWNER.search(title):
        return "security_owner"
    if CTO.search(title):
        return "technology_leader"
    if FOUNDER_CEO.search(title):
        return "founder_ceo"
    if ADJACENT.search(title):
        return "adjacent"
    return "unrelated"


def seniority(title: str) -> str:
    if C_LEVEL.search(title):
        return "c_level"
    if VP.search(title):
        return "vp"
    if HEAD_DIRECTOR.search(title):
        return "head_director"
    if MANAGER.search(title):
        return "manager"
    return "ic"


# Company size bands come from the ICP org_scale anchor of the latest assessment.
SMALL = "small"  # fewer than 30 people
MID = "mid"  # 30–500
LARGE = "large"  # more than 500


@dataclass
class SourceRef:
    category: str
    reliability: Decimal
    retrieved_at: datetime
    published_at: datetime | None
    excerpt: str
    document_id: Any = None
    url: str | None = None


@dataclass
class Candidate:
    full_name: str
    title: str
    sources: list[SourceRef]
    departed: bool = False
    linkedin_url: str | None = None


@dataclass
class ContactScore:
    total: Decimal
    breakdown: list[dict[str, Any]]
    role_category: str
    seniority: str
    identity: int
    employment: int
    departed: bool


def size_band(org_scale_anchor: str | None, excerpts: list[str]) -> str | None:
    """Map the ICP org_scale anchor to a band. The two-sided anchors are split by reading the cited excerpt numbers."""
    if org_scale_anchor == "30_500":
        return MID
    if org_scale_anchor in ("under_15_or_over_1000", "15_29_or_501_1000"):
        nums = [int(n.replace(",", "")) for x in excerpts for n in re.findall(r"\b\d{1,3}(?:,\d{3})+|\b\d+\b", x)]
        nums = [n for n in nums if 1 <= n <= 1_000_000]
        if not nums:
            return None
        return SMALL if max(nums) < 30 else LARGE
    return None


def _ownership(cat: str, band: str | None) -> tuple[int, str]:
    if cat == "security_owner":
        return 35, "Owns security / compliance"
    if cat == "technology_leader":
        return 28, "Technology leader; security usually sits with this role at growth stage"
    if cat == "founder_ceo":
        if band == LARGE:
            return 15, "Founder/CEO at a company of 500+ people: rarely owns compliance directly"
        return 25, "Founder/CEO at a company under ~500 people"
    if cat == "adjacent":
        return 15, "Adjacent function (IT, DevOps, operations)"
    return 0, "Role unrelated to security or compliance"


AUTHORITY = {"c_level": (25, "C-level / founder — budget owner"), "vp": (18, "VP"),
             "head_director": (12, "Head / Director"), "manager": (6, "Manager"), "ic": (0, "Individual contributor")}
SENIORITY = {"c_level": 15, "vp": 12, "head_director": 9, "manager": 5, "ic": 1}


def _stage(cat: str, band: str | None) -> tuple[int, str]:
    if band is None:
        return 5, "Company size unknown"
    fit = {
        SMALL: {"founder_ceo": 10, "technology_leader": 10, "security_owner": 5, "adjacent": 5},
        MID: {"security_owner": 10, "technology_leader": 10, "founder_ceo": 5, "adjacent": 5},
        LARGE: {"security_owner": 10, "technology_leader": 5, "adjacent": 5, "founder_ceo": 0},
    }[band].get(cat, 0)
    return fit, {10: "Role fits the company's size", 5: "Partial fit for the company's size",
                 0: "Poor fit for the company's size"}[fit]


def _employment(c: Candidate, now: datetime) -> tuple[int, str]:
    if c.departed:
        return 0, "Source says this person has left — cannot be contacted as a current decision-maker"
    best = 2
    reason = "Only undated or older third-party sources"
    for s in c.sources:
        # An official page read in this run and still live shows the person today unless it carries an old date.
        when = s.published_at or (s.retrieved_at if s.category in OFFICIAL else None)
        if when is None:
            continue
        age = (now - when).days
        if s.category in OFFICIAL and age <= 180 and best < 10:
            best, reason = 10, "Listed on the company's own site (current)"
        elif age <= 365 and best < 6:
            best, reason = 6, "Source dated within the last 12 months"
    return best, reason


def _identity(c: Candidate) -> tuple[int, str]:
    if any(s.category in OFFICIAL for s in c.sources):
        return 5, "Name and title on an official company page"
    if c.sources:
        return 3, "Single third-party source" if len(c.sources) == 1 else "Third-party sources only"
    return 0, "Inferred — no source"


def score_contact(c: Candidate, band: str | None, now: datetime | None = None) -> ContactScore:
    now = now or datetime.now(UTC)
    cat, sen = role_category(c.title), seniority(c.title)
    own, own_r = _ownership(cat, band)
    auth, auth_r = AUTHORITY[sen]
    stage, stage_r = _stage(cat, band)
    emp, emp_r = _employment(c, now)
    ident, ident_r = _identity(c)
    rows = [
        {"key": "problem_ownership", "label": "Problem ownership", "max": 35, "score": own, "reason": own_r},
        {"key": "authority", "label": "Decision authority", "max": 25, "score": auth, "reason": auth_r},
        {"key": "seniority", "label": "Seniority", "max": 15, "score": SENIORITY[sen], "reason": sen.replace("_", " / ")},
        {"key": "stage_relevance", "label": "Company stage relevance", "max": 10, "score": stage, "reason": stage_r},
        {"key": "current_employment", "label": "Current employment", "max": 10, "score": emp, "reason": emp_r},
        {"key": "identity_confidence", "label": "Identity confidence", "max": 5, "score": ident, "reason": ident_r},
    ]
    total = Decimal(sum(r["score"] for r in rows))
    return ContactScore(total=total, breakdown=rows, role_category=cat, seniority=sen, identity=ident,
                        employment=emp, departed=c.departed)


def rank_contacts(scored: list[tuple[Any, ContactScore]]) -> list[tuple[Any, str, str]]:
    """Primary = highest score ≥ 60 with identity ≥ 3 and current employment; ties go to higher problem ownership.
    Alternatives: other eligible people ≥ 50 (at most 3). Returns (item, rank, reason) in display order."""

    def own(cs: ContactScore) -> int:
        return cs.breakdown[0]["score"]

    order = sorted(scored, key=lambda x: (x[1].total, own(x[1])), reverse=True)
    out: list[tuple[Any, str, str]] = []
    primary_taken = False
    alternatives = 0
    for item, cs in order:
        if cs.departed or cs.employment == 0:
            out.append((item, "rejected", "Evidence that this person no longer works at the company"))
        elif cs.identity < 3:
            out.append((item, "rejected", "Identity not established by a source"))
        elif own(cs) < MIN_OWNERSHIP:
            out.append((item, "rejected", "Role has no ownership of security or compliance"))
        elif not primary_taken and cs.total >= PRIMARY_MIN:
            primary_taken = True
            out.append((item, "primary", f"Highest score ({cs.total}) at or above {PRIMARY_MIN}"))
        elif cs.total >= ALTERNATIVE_MIN and alternatives < 3:
            alternatives += 1
            out.append((item, "alternative", f"Score {cs.total} at or above {ALTERNATIVE_MIN}"))
        else:
            out.append((item, "rejected", f"Score {cs.total} below {ALTERNATIVE_MIN}" if cs.total < ALTERNATIVE_MIN
                        else "Lower-ranked than the alternatives already chosen"))
    return out
