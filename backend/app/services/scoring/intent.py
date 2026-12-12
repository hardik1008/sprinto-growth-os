"""Buying-intent rubric and deterministic scoring (docs/07-scoring-rubrics.md §2).

Intent is independent of ICP fit: it never changes the ICP decision. It orders the review queue and tells the
drafting agent which documented trigger to lead with. As with ICP, the model only proposes an anchor and cites
evidence; this module computes the points, coverage and band.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.services.scoring.icp import (
    Anchor,
    Criterion,
    EvidenceView,
    Judgement,
    _jsonable,
    score_criteria,
)

INTENT_PROMPT_VERSION = "intent-v1"

INTENT_SIGNALS: tuple[Criterion, ...] = (
    Criterion("explicit_requirement", "Explicit compliance requirement", 30, Decimal("0.75"), 180, (
        Anchor("public_pursuit", 30, "Publicly pursuing a named certification, or customers/RFPs explicitly require one"),
        Anchor("security_questionnaires", 15, "Mentions security reviews, questionnaires or customer due diligence"),
        Anchor("already_certified_no_new", 0, "Required certifications already held and no new requirement visible"),
    )),
    Criterion("audit_preparation", "Audit preparation", 25, Decimal("0.85"), 180, (
        Anchor("in_progress_or_expiring", 25, "Audit in progress, or a certificate/report expiring within 6 months"),
        Anchor("renewal_cycle", 10, "Certified with a periodic renewal or surveillance audit on record"),
        Anchor("no_audit_activity", 0, "Certificates current for more than 6 months; no audit activity visible"),
    )),
    Criterion("security_hiring", "Security / compliance hiring", 15, Decimal("0.95"), 90, (
        Anchor("open_grc_role", 15, "Open GRC, security or compliance role"),
        Anchor("eng_with_security", 8, "Engineering roles that mention security or compliance duties"),
        Anchor("none_visible", 0, "No such roles on the retrieved careers page"),
    )),
    Criterion("enterprise_activity", "Enterprise customer activity", 15, Decimal("0.75"), 365, (
        Anchor("new_enterprise", 15, "New enterprise customer or logo, enterprise tier, or SSO/SCIM launch (12 months)"),
        Anchor("existing_enterprise", 8, "Established enterprise customers or plan, nothing new"),
    )),
    Criterion("international_expansion", "International expansion", 10, Decimal("0.75"), 365, (
        Anchor("new_region", 10, "New US/EU/UK entity, office, customers or go-to-market hire (12 months)"),
        Anchor("existing_international", 5, "Already operates internationally, nothing new"),
        Anchor("domestic_only", 0, "Domestic only"),
    )),
    Criterion("funding_trigger", "Funding / growth trigger", 5, Decimal("0.75"), 365, (
        Anchor("recent_round", 5, "Funding round within 12 months, or a public sign of an active raise"),
        Anchor("no_recent_round", 0, "Last round more than 12 months ago"),
    )),
)
INTENT_BY_KEY = {c.key: c for c in INTENT_SIGNALS}
assert sum(c.max for c in INTENT_SIGNALS) == 100

HIGH_MIN = Decimal(60)
MEDIUM_MIN = Decimal(35)
MIN_COVERAGE = Decimal("0.40")


@dataclass
class IntentResult:
    total: Decimal
    known_max: int
    coverage: Decimal
    signals: list[dict[str, Any]]
    band: str  # high | medium | low | unknown
    top_trigger: str | None  # key of the strongest known signal, for the drafting angle


def score_intent(judgements: list[Judgement], evidence: dict[str, EvidenceView],
                 careers_page_retrieved: bool) -> IntentResult:
    rows, total, known_max = score_criteria(INTENT_SIGNALS, judgements, evidence, careers_page_retrieved)
    coverage = (Decimal(known_max) / Decimal(100)).quantize(Decimal("0.001"))
    if coverage < MIN_COVERAGE:
        band = "unknown"
    elif total >= HIGH_MIN:
        band = "high"
    elif total >= MEDIUM_MIN:
        band = "medium"
    else:
        band = "low"
    known = [r for r in rows if r["status"] == "known" and r["score"] and r["score"] > 0]
    top = max(known, key=lambda r: (r["score"] / r["max"], r["max"]))["key"] if known else None
    _jsonable(rows)
    return IntentResult(total=total, known_max=known_max, coverage=coverage, signals=rows, band=band, top_trigger=top)


def intent_rubric_for_prompt() -> str:
    lines = []
    for c in INTENT_SIGNALS:
        lines.append(f"## {c.key} — {c.label} (max {c.max})")
        for a in c.anchors:
            lines.append(f"- anchor_id `{a.id}` ({a.points} pts): {a.label}")
    return "\n".join(lines)
