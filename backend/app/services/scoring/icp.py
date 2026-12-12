"""ICP rubric and deterministic scoring (docs/07-scoring-rubrics.md §1).

The language model only *selects an anchor and cites evidence* per criterion. Everything that turns
that proposal into a number or a decision lives here, in plain code, and is unit-tested.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

PROMPT_VERSION = "icp-v4"


@dataclass(frozen=True)
class Anchor:
    id: str
    points: int
    label: str


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    max: int
    min_reliability: Decimal
    freshness_days: int
    anchors: tuple[Anchor, ...]


ICP_CRITERIA: tuple[Criterion, ...] = (
    Criterion("b2b_saas", "B2B SaaS business model", 20, Decimal("0.75"), 365, (
        Anchor("b2b_saas", 20, "Clear B2B SaaS sold to businesses"),
        Anchor("b2b_software_hybrid", 12, "B2B software with services / hybrid model"),
        Anchor("b2b_non_software", 5, "B2B but not software, or B2C SaaS with a business tier"),
        Anchor("consumer", 0, "Consumer or non-software business"),
    )),
    Criterion("growth_stage", "Growth-stage evidence", 15, Decimal("0.85"), 1095, (
        Anchor("series_a_c", 15, "Series A–C raised within 36 months"),
        Anchor("seed_strong_or_series_d", 8, "Seed with strong growth signals, or Series D"),
        Anchor("bootstrapped_scale", 8, "Bootstrapped with clear scale"),
        Anchor("early_or_mature", 2, "Pre-seed, public company or large enterprise"),
    )),
    Criterion("compliance_urgency", "Compliance urgency", 25, Decimal("0.85"), 365, (
        Anchor("active_programme", 25, "Publicly pursuing/announcing SOC 2, ISO 27001 or GDPR programme, or hiring for it now"),
        Anchor("regulated_buyers_no_cert", 18, "Sells to regulated/enterprise buyers who demand certification; no certification visible"),
        Anchor("partial_coverage", 12, "Has a trust/security page but gaps (e.g. SOC 2 only while expanding to the EU)"),
        Anchor("mature_programme", 4, "Mature: multiple certifications and an in-house GRC team"),
        Anchor("no_relevance", 0, "No compliance relevance"),
    )),
    Criterion("enterprise_exposure", "Enterprise exposure", 15, Decimal("0.75"), 730, (
        Anchor("enterprise", 15, "Named enterprise, US or government customers; enterprise plan; SSO/SAML; procurement docs"),
        Anchor("mid_market_upmarket", 9, "Mid-market focus with upmarket moves"),
        Anchor("smb_only", 3, "SMB customers only"),
    )),
    Criterion("org_scale", "Organisational scale", 10, Decimal("0.75"), 365, (
        Anchor("30_500", 10, "30–500 employees"),
        Anchor("15_29_or_501_1000", 6, "15–29 or 501–1,000 employees"),
        Anchor("under_15_or_over_1000", 2, "Fewer than 15 or more than 1,000 employees"),
    )),
    Criterion("security_hiring", "Security hiring", 5, Decimal("0.95"), 90, (
        Anchor("open_security_role", 5, "Open security / GRC / compliance role"),
        Anchor("eng_with_security", 3, "Engineering roles mentioning security duties"),
        Anchor("none_visible", 0, "No security hiring visible on the retrieved careers page"),
    )),
    Criterion("industry", "Industry relevance", 5, Decimal("0.75"), 730, (
        Anchor("priority_industry", 5, "BFSI, healthcare, defence, HR tech or deep tech"),
        Anchor("b2b_customer_data", 3, "Other B2B SaaS handling customer data"),
        Anchor("low_sensitivity", 1, "Low data sensitivity"),
    )),
    Criterion("growth_signals", "Growth signals", 5, Decimal("0.75"), 365, (
        Anchor("strong", 5, "Recent launches, new regions, headcount growth or notable partnerships (12 months)"),
        Anchor("some", 3, "Some growth signals"),
        Anchor("none", 0, "No growth signals"),
    )),
)
CRITERIA_BY_KEY = {c.key: c for c in ICP_CRITERIA}
GATE_TAGS = ("competitor_signal", "acquisition_or_shutdown")
INTENT_TAGS = ("audit_timeline", "international_expansion")  # used by the buying-intent rubric
ALL_TAGS = tuple(c.key for c in ICP_CRITERIA) + GATE_TAGS + INTENT_TAGS
assert sum(c.max for c in ICP_CRITERIA) == 100

STALE_FACTOR = Decimal("0.5")
QUALIFIED_MIN = Decimal(80)
REVIEW_MIN = Decimal(65)
MIN_COVERAGE = Decimal("0.60")
HARD_GATE_RELIABILITY = Decimal("0.85")


@dataclass
class EvidenceView:
    """What scoring needs to know about one evidence item."""

    id: str
    reliability: Decimal
    verbatim_verified: bool
    claim_type: str  # fact | inference
    freshness_days: int | None
    duplicate_of: str | None = None
    excerpt: str = ""


@dataclass
class Judgement:
    criterion: str
    anchor_id: str | None
    evidence_ids: list[str]
    rationale: str


@dataclass
class ScoringInput:
    judgements: list[Judgement]
    evidence: dict[str, EvidenceView]
    careers_page_retrieved: bool
    competitor_evidence_ids: list[str] = field(default_factory=list)
    acquisition_evidence_ids: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)  # {criterion, side_a, side_b, note}
    suppressed: bool = False
    site_reachable: bool = True
    customer_list_configured: bool = False


@dataclass
class ScoringResult:
    total: Decimal
    known_max: int
    coverage: Decimal
    criteria: list[dict[str, Any]]
    gates: list[dict[str, Any]]
    decision: str


def _q(d: Decimal) -> Decimal:
    return d.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def evidence_factor(ev: EvidenceView, freshness_days: int) -> Decimal:
    """Reliability of one item for a criterion, after the inference cap and staleness."""
    rel = min(ev.reliability, Decimal("0.25")) if ev.claim_type == "inference" else ev.reliability
    if ev.freshness_days is not None and ev.freshness_days > freshness_days:
        rel *= STALE_FACTOR
    return min(rel, Decimal(1))


def _resolve(ids: list[str], evidence: dict[str, EvidenceView]) -> list[EvidenceView]:
    out: list[EvidenceView] = []
    seen: set[str] = set()
    for i in ids:
        ev = evidence.get(i)
        if ev and ev.duplicate_of and ev.duplicate_of in evidence:
            ev = evidence[ev.duplicate_of]
        if ev and ev.id not in seen:
            seen.add(ev.id)
            out.append(ev)
    return out


# A competitor rejection needs the excerpt to say the company SELLS or AUTOMATES security compliance.
# Holding a certificate ("we are SOC 2 compliant") or automating something else (contracts, billing) does not
# count. Both false positives were found by the calibration set (SpotDraft; Hevo, Chargebee, Shopify).
_FRAMEWORK = r"(?:soc\s?2|iso\s?27001|hipaa|gdpr|pci[\s-]?dss|security compliance|your compliance)"
COMPLIANCE_PRODUCT = re.compile(
    r"compliance[\s-]automation|automat\w*\W+(?:\w+\W+){0,8}?" + _FRAMEWORK
    + r"|continuous compliance|\bgrc\s+(?:platform|software|tool|solution)|trust management platform"
    + r"|(?:get|become|achieve)\s+(?:\w+\s+){0,3}?(?:soc\s?2|iso\s?27001)\s+(?:compliant|certified|ready)\s+(?:in|fast|faster)",
    re.IGNORECASE,
)
CONFLICT_MIN_RELIABILITY = Decimal("0.75")


def _strong(ids: list[str], evidence: dict[str, EvidenceView]) -> list[EvidenceView]:
    return [e for e in _resolve(ids, evidence)
            if e.verbatim_verified and e.claim_type == "fact" and e.reliability >= HARD_GATE_RELIABILITY]


def score_criteria(criteria: tuple[Criterion, ...], judgements: list[Judgement], evidence: dict[str, EvidenceView],
                   careers_page_retrieved: bool) -> tuple[list[dict[str, Any]], Decimal, int]:
    """Turn the model's anchor proposals into points. Shared by the ICP and buying-intent rubrics.
    Returns (rows, total, known_max); `best_reliability` is kept on each known row for gates."""
    keys = {c.key for c in criteria}
    by_criterion = {j.criterion: j for j in judgements if j.criterion in keys}
    rows: list[dict[str, Any]] = []
    total = Decimal(0)
    known_max = 0
    for c in criteria:
        j = by_criterion.get(c.key)
        row: dict[str, Any] = {"key": c.key, "label": c.label, "max": c.max, "score": None, "status": "unknown",
                               "anchor_id": None, "anchor_label": None, "evidence_ids": [], "rationale": None,
                               "evidence_factor": None, "note": None, "anchor_points": None,
                               "best_reliability": None}
        rows.append(row)
        if j is None or not j.anchor_id:
            row["note"] = "No qualifying evidence found"
            row["rationale"] = j.rationale if j else None
            continue
        row["rationale"] = j.rationale
        anchor = next((a for a in c.anchors if a.id == j.anchor_id), None)
        if anchor is None:
            row["note"] = f"Model proposed an unknown anchor '{j.anchor_id}' — ignored"
            continue
        cited = _resolve(j.evidence_ids, evidence)
        row["evidence_ids"] = [e.id for e in cited]

        # "None visible" for hiring is a known zero only if a careers page was actually read.
        if anchor.id == "none_visible":
            if careers_page_retrieved:
                row.update(status="known", score=Decimal(0), anchor_id=anchor.id, anchor_label=anchor.label,
                           evidence_factor=Decimal(1), anchor_points=0)
                known_max += c.max
            else:
                row["note"] = "Careers page not retrieved — absence of hiring cannot be established"
            continue

        verified = [e for e in cited if e.verbatim_verified]
        if not cited:
            row["note"] = "Model cited no evidence — treated as unknown"
            continue
        if not verified:
            row["note"] = "Cited excerpts were not found verbatim in their sources — treated as unknown"
            continue
        factor = max(evidence_factor(e, c.freshness_days) for e in verified)
        best_rel = max((min(e.reliability, Decimal("0.25")) if e.claim_type == "inference" else e.reliability)
                       for e in verified)
        if best_rel < c.min_reliability:
            row["note"] = f"Best evidence reliability {best_rel} is below the {c.min_reliability} minimum"
            continue
        score = _q(Decimal(anchor.points) * factor)
        row.update(status="known", score=score, anchor_id=anchor.id, anchor_label=anchor.label, evidence_factor=factor,
                   anchor_points=anchor.points, best_reliability=best_rel)
        if factor < 1 and any(e.freshness_days is not None and e.freshness_days > c.freshness_days for e in verified):
            row["note"] = "Evidence older than the freshness window — down-weighted"
        total += score
        known_max += c.max
    return rows, _q(total), known_max


def _jsonable(rows: list[dict[str, Any]]) -> None:
    for r in rows:
        for k in ("score", "evidence_factor", "best_reliability"):
            if isinstance(r.get(k), Decimal):
                r[k] = float(r[k])


def score_icp(inp: ScoringInput) -> ScoringResult:
    rows, total, known_max = score_criteria(ICP_CRITERIA, inp.judgements, inp.evidence, inp.careers_page_retrieved)
    b2b = next(r for r in rows if r["key"] == "b2b_saas")
    b2b_consumer_strong = (b2b["status"] == "known" and b2b["anchor_points"] == 0
                           and b2b["best_reliability"] is not None and b2b["best_reliability"] >= HARD_GATE_RELIABILITY)

    coverage = (Decimal(known_max) / Decimal(100)).quantize(Decimal("0.001"))
    gates: list[dict[str, Any]] = []

    def gate(key: str, kind: str, triggered: bool, detail: str, evidence_ids: list[str] | None = None) -> None:
        gates.append({"key": key, "kind": kind, "triggered": triggered, "detail": detail,
                      "evidence_ids": evidence_ids or []})

    competitor = [e for e in _strong(inp.competitor_evidence_ids, inp.evidence) if COMPLIANCE_PRODUCT.search(e.excerpt)]
    acquisition = _strong(inp.acquisition_evidence_ids, inp.evidence)
    material = {"b2b_saas", "growth_stage", "org_scale"}
    # Conflicts count only between reliable, verified facts: a 0.30 snippet disagreeing with the company's own
    # announcement is noise, not a conflict (found by the calibration set).
    conflicts = []
    for cf in inp.conflicts:
        sides = []
        for key in ("side_a", "side_b"):
            sides.append([e for e in _resolve(cf.get(key, []), inp.evidence)
                          if e.verbatim_verified and e.claim_type == "fact" and e.reliability >= CONFLICT_MIN_RELIABILITY])
        if cf.get("criterion") in material and all(sides):
            conflicts.append({**cf, "evidence_ids": [e.id for side in sides for e in side]})
    no_evidence = not inp.evidence

    gate("not_b2b", "reject", b2b_consumer_strong, "Strong evidence that the company is not B2B")
    gate("competitor", "reject", bool(competitor), "Company sells compliance automation (direct competitor)",
         [e.id for e in competitor])
    gate("suppressed", "reject", inp.suppressed, "Domain is on the workspace suppression list")
    gate("unreachable", "reject", (not inp.site_reachable) and no_evidence,
         "Website unreachable and no third-party evidence that the company exists")
    gate("conflicting_evidence", "review", bool(conflicts),
         "; ".join(cf.get("note", "") for cf in conflicts)[:500] or "Conflicting evidence on B2B model, stage or scale",
         sorted({i for cf in conflicts for i in cf.get("evidence_ids", [])}))
    gate("acquisition_or_shutdown", "review", bool(acquisition), "Acquisition or shutdown signals",
         [e.id for e in acquisition])
    gate("existing_customer", "review", False,
         "Checked against the customer exclusion list" if inp.customer_list_configured
         else "Not checked — no customer exclusion list configured yet")

    if any(g["triggered"] and g["kind"] == "reject" for g in gates):
        decision = "not_qualified"
    elif coverage < MIN_COVERAGE:
        decision = "insufficient_evidence"
    elif any(g["triggered"] and g["kind"] == "review" for g in gates):
        decision = "needs_review"
    elif total >= QUALIFIED_MIN:
        decision = "qualified"
    elif total >= REVIEW_MIN:
        decision = "needs_review"
    else:
        decision = "not_qualified"

    _jsonable(rows)
    return ScoringResult(total=total, known_max=known_max, coverage=coverage, criteria=rows, gates=gates,
                         decision=decision)


# Calibration showed a single scoring call can move a company by ~10 points between runs. Each run therefore
# scores several independent samples of the same evidence; code takes the median and flags disagreement.
NEAR_THRESHOLD_POINTS = Decimal(5)


@dataclass
class Consensus:
    result: ScoringResult  # the median sample, with its decision replaced by the consensus decision
    samples: list[dict[str, Any]]
    flags: list[str]


def combine_samples(results: list[ScoringResult], failed: int = 0) -> Consensus:
    """Median of independently scored samples. The decision stands only if every sample agrees;
    otherwise the company goes to human review. A score close to a band edge is flagged, not changed."""
    if not results:
        raise ValueError("no scoring samples")
    ordered = sorted(results, key=lambda r: r.total)
    chosen = ordered[(len(ordered) - 1) // 2]  # lower middle for an even count: the conservative pick
    decisions = [r.decision for r in results]
    samples = [{"score": float(r.total), "decision": r.decision, "coverage": float(r.coverage)} for r in results]
    flags: list[str] = []
    gates = list(chosen.gates)
    decision = chosen.decision
    if len(results) > 1:
        split = len(set(decisions)) > 1
        gates.append({"key": "split_decision", "kind": "review", "triggered": split,
                      "detail": (f"Independent scoring samples disagreed: {', '.join(d.replace('_', ' ') for d in decisions)}"
                                 if split else f"{len(results)} independent scoring samples agreed"),
                      "evidence_ids": []})
        if split:
            flags.append("split_decision")
            decision = "needs_review"
    score_decided = not any(g["triggered"] and g["kind"] == "reject" for g in chosen.gates) \
        and chosen.coverage >= MIN_COVERAGE
    if score_decided and any(abs(chosen.total - edge) < NEAR_THRESHOLD_POINTS for edge in (REVIEW_MIN, QUALIFIED_MIN)):
        flags.append("near_threshold")
    if failed:
        flags.append("partial_samples")
    return Consensus(
        result=ScoringResult(total=chosen.total, known_max=chosen.known_max, coverage=chosen.coverage,
                             criteria=chosen.criteria, gates=gates, decision=decision),
        samples=[*samples, *({"score": None, "decision": None, "error": True} for _ in range(failed))],
        flags=flags,
    )


def rubric_for_prompt() -> str:
    lines = []
    for c in ICP_CRITERIA:
        lines.append(f"## {c.key} — {c.label} (max {c.max})")
        for a in c.anchors:
            lines.append(f"- anchor_id `{a.id}` ({a.points} pts): {a.label}")
    return "\n".join(lines)
