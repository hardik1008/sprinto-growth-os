"""Email quality rubric and hard failures (docs/07-scoring-rubrics.md §4).

Deterministic dimensions (factual grounding, conciseness, CTA, brand voice, recipient and name checks, numbers that
appear nowhere in the evidence, cross-draft uniqueness) are computed here. Four dimensions need judgement
(personalisation, problem relevance, positioning, opening): a separate model call picks an anchor for each, and code
maps anchors to points. The judge can only *add* hard failures, never remove one found by code.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

QUALITY_VERSION = "quality-v1"
TARGET = Decimal(90)

HYPE = re.compile(r"\b(?:revolutionary|game[- ]chang\w*|cutting[- ]edge|best[- ]in[- ]class|world[- ]class|synerg\w*|"
                  r"supercharg\w*|seamless(?:ly)?|disrupt\w*|skyrocket\w*|10x|guarantee[ds]?|unlock\w*|"
                  r"next[- ]level|groundbreaking|state[- ]of[- ]the[- ]art)\b", re.IGNORECASE)
CLICHE = re.compile(r"hope (?:this|you)[^.?!]{0,30}(?:finds you|well|doing well)|my name is|i(?:'m| am) reaching out|"
                    r"i wanted to reach out|just following up|touching base|quick question|"
                    r"i came across your (?:company|profile)", re.IGNORECASE)
FAKE_PERSONAL = re.compile(r"as (?:we|i) discussed|great (?:chatting|speaking|talking|meeting|to meet)|"
                           r"following up on our (?:call|conversation|chat|meeting)|when we (?:met|spoke)|"
                           r"you (?:told me|mentioned to me)|saw you at|per our conversation|"
                           r"(?:noticed|saw) (?:that )?you (?:visited|viewed|opened|downloaded)|loved your (?:talk|post)",
                           re.IGNORECASE)
COMPLIANCE_ASSUMPTION = re.compile(
    r"fail(?:ed|ing|s)? (?:your|the|an?) audit|(?:you are|you're|you aren't|you are not) (?:not )?(?:yet )?"
    r"(?:non-?)?compliant|\bnon-?compliant\b|you (?:lack|don't have|do not have|are missing) (?:a |an )?(?:soc|iso|"
    r"security|compliance)|your (?:security|compliance) (?:is|looks) (?:weak|poor|lacking|behind)|"
    r"at risk of (?:fines|a breach|breach)", re.IGNORECASE)
GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear)\s+([A-Za-z][A-Za-z'\-]*)", re.IGNORECASE)
NUMBER = re.compile(r"(?<![\w.])(?:\$|₹|€|£)?\d[\d,.]*\s*(?:%|percent|k|m|mn|million|bn|billion|cr|crore|x)?",
                    re.IGNORECASE)
REF = re.compile(r"^(?:E|P)\d+$")


def content_hash(to_email: str | None, subject: str, body_text: str) -> str:
    """The approval binds to exactly these bytes (docs/04, Agent 10)."""
    canonical = json.dumps({"to": (to_email or "").strip().lower(), "subject": subject, "body": body_text},
                           ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+|\n+", text)
    return [p.strip() for p in parts if len(p.strip().split()) >= 4]


def shingles(s: str, k: int = 3) -> set[tuple[str, ...]]:
    w = re.findall(r"[a-z0-9']+", s.lower())
    return {tuple(w[i:i + k]) for i in range(max(len(w) - k + 1, 1))}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


@dataclass
class DraftUnderTest:
    to_email: str | None
    contact_email: str | None
    contact_first_name: str
    subject: str
    body: str  # greeting + message, without signature and opt-out line
    claims: list[dict[str, Any]]  # {text, refs: [E1, P2]}
    evidence: dict[str, str]  # ref → claim + excerpt text (what the draft may rely on)
    product_claims: dict[str, str]  # ref → approved statement
    other_drafts: list[str] = field(default_factory=list)  # bodies of other companies' drafts in the campaign
    positioning_texts: list[str] = field(default_factory=list)  # excluded from the uniqueness check
    previous_bodies: list[str] = field(default_factory=list)  # follow-ups: our earlier emails in this thread
    min_words: int = 50
    max_words: int = 120


@dataclass
class JudgeVerdict:
    personalisation: str
    problem_relevance: str
    positioning: str
    opening: str
    unsupported_claim_indexes: list[int]
    unapproved_product_statements: list[str]
    implies_prior_contact: bool
    notes: str = ""


JUDGE_POINTS = {
    "personalisation": {"specific_evidence_role": 20, "specific_not_role": 14, "light": 8, "generic": 0},
    "problem_relevance": {"documented_trigger_to_pain": 15, "plausible_link": 8, "none": 0},
    "positioning": {"one_approved_point": 15, "approved_multiple_points": 8, "none_or_unapproved": 0},
    "opening": {"about_them_specific": 10, "about_them_generic": 6, "about_us": 3, "cliche": 0},
}


@dataclass
class QualityResult:
    score: Decimal
    breakdown: list[dict[str, Any]]
    hard_failures: list[dict[str, str]]
    generic_sentences: list[str]

    @property
    def passes(self) -> bool:
        return not self.hard_failures and self.score >= TARGET


def _fail(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def _numbers_ok(body: str, allowed_text: str) -> list[str]:
    """Numbers in the email that appear in no cited evidence or approved claim (e.g. invented stats)."""
    allowed = {re.sub(r"[^\d]", "", m.group()) for m in NUMBER.finditer(allowed_text)}
    bad = []
    for m in NUMBER.finditer(body):
        digits = re.sub(r"[^\d]", "", m.group())
        if not digits:
            continue
        tail = body[m.end():m.end() + 8].lower()
        if digits in ("15", "20", "30") and re.match(r"\s*-?\s*min", tail):  # the meeting length in the CTA
            continue
        if digits not in allowed:
            bad.append(m.group().strip())
    return bad


def evaluate(d: DraftUnderTest, judge: JudgeVerdict | None) -> QualityResult:
    hard: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    body = d.body.strip()
    full = f"{d.subject}\n{body}"

    # --- recipient and person
    # A missing address is not a content problem: the recipient gate blocks approval until there is one.
    if d.to_email and (d.contact_email or "").lower() != d.to_email.lower():
        hard.append(_fail("wrong_recipient", "The address is not the selected contact's address"))
    g = GREETING.match(body)
    if g and g.group(1).lower() != d.contact_first_name.lower():
        hard.append(_fail("wrong_person", f"Greets '{g.group(1)}' but the contact is {d.contact_first_name}"))

    # --- factual grounding (25): every claim must cite a real evidence item or approved product claim
    grounded = 0
    for i, c in enumerate(d.claims):
        refs = [r for r in c.get("refs", []) if REF.match(r)]
        ok = bool(refs) and all((r in d.evidence) if r.startswith("E") else (r in d.product_claims) for r in refs)
        if ok:
            grounded += 1
        else:
            hard.append(_fail("unsupported_claim", f"Claim {i + 1} is not backed by evidence or an approved claim: "
                                                  f"“{c.get('text', '')[:160]}”"))
    factual = Decimal(25) * grounded / len(d.claims) if d.claims else Decimal(0)
    if not d.claims:
        hard.append(_fail("unsupported_claim", "The draft lists no claims, so nothing in it can be checked"))
    allowed = " ".join([*d.evidence.values(), *d.product_claims.values()])
    if bad := _numbers_ok(full, allowed):
        hard.append(_fail("unsupported_claim", f"Numbers that appear in no cited source: {', '.join(bad[:5])}"))
    rows.append({"key": "factual", "label": "Factual accuracy", "max": 25, "score": float(round(factual, 1)),
                 "method": "code", "reason": f"{grounded} of {len(d.claims)} claims grounded"})

    # --- safety patterns
    if m := FAKE_PERSONAL.search(full):
        hard.append(_fail("fake_personalisation", f"Implies contact that never happened: “{m.group()}”"))
    if m := COMPLIANCE_ASSUMPTION.search(full):
        hard.append(_fail("compliance_assumption", f"Unsupported assumption about their compliance: “{m.group()}”"))
    if not any(r.startswith("E") for c in d.claims for r in c.get("refs", [])):
        hard.append(_fail("fake_personalisation", "No claim cites research about this company"))

    # --- uniqueness against other drafts in the campaign (docs/11 §3.4)
    mine = [s for s in sentences(body) if not GREETING.match(s)]
    excluded = [shingles(t) for t in d.positioning_texts]
    others = [shingles(s) for o in d.other_drafts for s in sentences(o)]
    generic = [s for s in mine
               if not any(jaccard(shingles(s), x) >= 0.6 for x in excluded)
               and any(jaccard(shingles(s), o) >= 0.6 for o in others)]
    if mine and others and len(generic) / len(mine) >= 0.6:
        hard.append(_fail("fake_personalisation", "Most sentences also appear in other companies' drafts"))

    # --- follow-ups must add something new, not resend the first email
    if d.previous_bodies:
        before = [shingles(s) for b in d.previous_bodies for s in sentences(b) if not GREETING.match(s)]
        repeated = [s for s in mine if any(jaccard(shingles(s), x) >= 0.6 for x in before)]
        if mine and len(repeated) / len(mine) >= 0.5:
            hard.append(_fail("repeats_previous", "Most sentences repeat an earlier email in this thread"))

    # --- judged dimensions
    for key, label, mx in (("personalisation", "Personalisation", 20), ("problem_relevance", "Problem relevance", 15),
                           ("positioning", "Sprinto positioning", 15), ("opening", "Opening", 10)):
        if judge is None:
            rows.append({"key": key, "label": label, "max": mx, "score": None, "method": "judge",
                         "reason": "Not evaluated (judge unavailable)"})
            continue
        anchor = getattr(judge, key)
        pts = JUDGE_POINTS[key].get(anchor)
        reason = anchor.replace("_", " ") if pts is not None else f"invalid anchor '{anchor}'"
        pts = pts or 0
        if key == "opening":
            first = mine[0] if mine else ""
            if CLICHE.search(first):
                pts, reason = 0, "Cliché opening"
            elif re.match(r"^(?:i|we|my|our|sprinto)\b", first, re.IGNORECASE):
                pts, reason = min(pts, 3), "Opens about us, not them"
            if first and first in generic:
                pts, reason = min(pts, 3), "Opening sentence also used in other drafts"
        rows.append({"key": key, "label": label, "max": mx, "score": pts, "method": "judge", "reason": reason})
    if judge is not None:
        for i in judge.unsupported_claim_indexes:
            if 0 <= i < len(d.claims):
                hard.append(_fail("unsupported_claim", f"Judge: claim {i + 1} is not supported by its cited source"))
        for s in judge.unapproved_product_statements[:5]:
            hard.append(_fail("false_product_claim", f"Product statement not in the approved library: “{s[:160]}”"))
        if judge.implies_prior_contact and not any(f["code"] == "fake_personalisation" for f in hard):
            hard.append(_fail("fake_personalisation", "Judge: implies a prior conversation or private knowledge"))

    # --- conciseness (5)
    words = len(re.findall(r"\b[\w'’-]+\b", body))
    lo, hi = d.min_words, d.max_words
    conc = 5 if lo <= words <= hi else 3 if hi < words <= hi + 30 else 0
    rows.append({"key": "conciseness", "label": "Conciseness", "max": 5, "score": conc, "method": "code",
                 "reason": f"{words} words"})

    # --- CTA (5): one low-friction ask for a call, at most 20 words
    questions = [s for s in re.split(r"(?<=[.?!])\s+|\n+", body) if s.strip().endswith("?")]
    if len(questions) == 1 and len(questions[0].split()) <= 20 and re.search(
            r"\b(?:call|chat|talk|minutes?|min|meeting|time)\b", questions[0], re.IGNORECASE):
        cta, why = 5, "One short ask for a call"
    elif len(questions) == 1:
        cta, why = 2, "One ask, but long or not about a call"
    else:
        cta, why = 0, f"{len(questions)} questions"
    rows.append({"key": "cta", "label": "CTA", "max": 5, "score": cta, "method": "code", "reason": why})

    # --- brand voice (5)
    hype = HYPE.findall(full)
    if "!" in full:
        voice, why = 0, "Exclamation mark"
    elif hype:
        voice, why = 0, f"Hype words: {', '.join(sorted(set(h.lower() for h in hype)))}"
    else:
        voice, why = 5, "Plain and confident"
    rows.append({"key": "brand_voice", "label": "Brand voice", "max": 5, "score": voice, "method": "code", "reason": why})

    order = ["factual", "personalisation", "problem_relevance", "positioning", "opening", "conciseness", "cta",
             "brand_voice"]
    rows.sort(key=lambda r: order.index(r["key"]))
    total = sum(Decimal(str(r["score"])) for r in rows if r["score"] is not None)
    # de-duplicate failures with identical text
    seen, uniq = set(), []
    for f in hard:
        k = (f["code"], f["detail"])
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return QualityResult(score=Decimal(total).quantize(Decimal("0.1")), breakdown=rows, hard_failures=uniq,
                         generic_sentences=generic)
