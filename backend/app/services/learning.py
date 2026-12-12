"""Agent 16, learning from reviewer edits.

How it works, and what it never does:

* When a person approves a draft whose text they changed, the agent's last version is compared with the approved
  version. The comparison is deterministic: length, subject line, opening sentence, closing ask, and phrases the
  reviewer deleted. Each finding is a *signal* stored on a `LearningExample`.
* A rule is **proposed** only when the same signal appears in at least `MIN_SUPPORT` approved drafts for at least
  `MIN_SUPPORT` different companies. The proposed wording is generated from a template and the real examples.
* A proposed rule does nothing until a person activates it (they may reword it first). Only **active** rules are
  put in the drafting prompt, and every draft version records which rules it was written with.
* Rules are versioned. Retiring switches one off; activating an older version rolls back to it. A rejected rule is
  proposed again only if `MIN_SUPPORT` new examples appear that the rejected version had not seen.
* No model is fine-tuned, and no rule is activated automatically.
"""

from __future__ import annotations

import logging
import re
import statistics
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Company,
    DraftKind,
    DraftVersion,
    EmailDraft,
    LearningExample,
    LearningRule,
    LearningRuleStatus,
    Workspace,
)

log = logging.getLogger("sgos.learning")

MIN_SUPPORT = 3
MAX_ACTIVE_RULES = 12
MAX_RULE_CHARS = 600
MAX_PHRASE_PROPOSALS = 5
LEARNABLE_KINDS = {k.value for k in DraftKind if k != DraftKind.scheduling}

_WORD = re.compile(r"[a-z0-9][a-z0-9'’-]*")
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")
_GREETING = re.compile(r"^(hi|hello|hey|dear|good (morning|afternoon|evening))\b", re.I)
_STOP = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "for", "with", "at", "by", "from", "is", "are",
    "was", "be", "it", "this", "that", "you", "your", "we", "our", "i", "me", "my", "as", "if", "so", "do", "can",
}


# ---------------------------------------------------------------- text helpers
def words(s: str) -> list[str]:
    return _WORD.findall(s.lower())


def _norm(s: str) -> str:
    return " ".join(words(s))


def _jaccard(a: str, b: str) -> float:
    x, y = set(words(a)), set(words(b))
    return len(x & y) / len(x | y) if x and y else (1.0 if not x and not y else 0.0)


@dataclass
class Parts:
    greeting: str
    sentences: list[str]

    @property
    def opening(self) -> str:
        return self.sentences[0] if self.sentences else ""

    @property
    def ask(self) -> str:
        questions = [s for s in self.sentences if s.rstrip().endswith("?")]
        return questions[-1] if questions else (self.sentences[-1] if self.sentences else "")

    @property
    def word_count(self) -> int:
        return sum(len(words(s)) for s in self.sentences)


def split_message(message: str) -> Parts:
    lines = [ln.strip() for ln in message.strip().splitlines()]
    greeting = ""
    for i, ln in enumerate(lines):
        if not ln:
            continue
        if _GREETING.match(ln) and len(ln) <= 60:
            greeting, lines = ln, lines[i + 1:]
        break
    sentences = [s.strip() for s in _SENT.split("\n".join(lines)) if s and len(words(s)) >= 2]
    return Parts(greeting, sentences)


def _ngrams(ws: list[str], n: int = 3) -> set[tuple[str, ...]]:
    return {tuple(ws[i:i + n]) for i in range(len(ws) - n + 1)}


# ---------------------------------------------------------------- comparing one edit
def compare(kind: str, orig_subject: str, orig_message: str, new_subject: str, new_message: str) -> tuple[list, dict]:
    """Signals for one reviewer edit. Pure function: same input, same output."""
    a, b = split_message(orig_message), split_message(new_message)
    signals: list[dict] = []
    stats = {"words_from": a.word_count, "words_to": b.word_count}
    if a.word_count:
        ratio = b.word_count / a.word_count
        stats["length_ratio"] = round(ratio, 3)
        if ratio <= 0.8:
            signals.append({"key": "length:shorter", "category": "length",
                            "detail": {"from": a.word_count, "to": b.word_count}})
        elif ratio >= 1.25:
            signals.append({"key": "length:longer", "category": "length",
                            "detail": {"from": a.word_count, "to": b.word_count}})
    if kind == DraftKind.first_touch.value and _norm(orig_subject) != _norm(new_subject):
        signals.append({"key": "subject", "category": "subject", "detail": {"from": orig_subject, "to": new_subject}})
    if a.opening and b.opening and _jaccard(a.opening, b.opening) < 0.6:
        signals.append({"key": "opening", "category": "opening", "detail": {"from": a.opening, "to": b.opening}})
    if a.ask and b.ask and _jaccard(a.ask, b.ask) < 0.6:
        signals.append({"key": "cta", "category": "cta", "detail": {"from": a.ask, "to": b.ask}})

    # Phrases the reviewer took out: sentences removed or heavily rewritten, minus any 3-word run still present.
    kept = _ngrams(words(new_message))
    removed_sentences, removed = [], set()
    for s in a.sentences:
        if max((_jaccard(s, t) for t in b.sentences), default=0.0) < 0.5:
            removed_sentences.append(s)
            removed |= {g for g in _ngrams(words(s)) if g not in kept and not set(g) <= _STOP}
    if removed:
        signals.append({"key": "removed", "category": "phrase",
                        "detail": {"sentences": removed_sentences[:8], "ngrams": sorted(" ".join(g) for g in removed)}})
    return signals, stats


def _original_version(db: Session, v: DraftVersion) -> DraftVersion | None:
    """The agent version the reviewer started from (walk back through human edits)."""
    seen = set()
    cur = v
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        if cur.author == "agent":
            return cur
        cur = db.get(DraftVersion, cur.parent_version_id) if cur.parent_version_id else None
    return None


def record_example(db: Session, draft: EmailDraft, approved: DraftVersion) -> LearningExample | None:
    """Called when a draft is approved. Records nothing if the reviewer approved the agent's text unchanged."""
    from app.services.drafting.agent import strip_footer

    if draft.kind.value not in LEARNABLE_KINDS or approved.author != "human":
        return None
    if db.scalar(select(LearningExample.id).where(LearningExample.edited_version_id == approved.id)):
        return None
    original = _original_version(db, approved)
    if original is None:
        return None
    ws = db.get(Workspace, draft.workspace_id)
    signals, stats = compare(draft.kind.value, original.subject, strip_footer(original.body_text, ws),
                             approved.subject, strip_footer(approved.body_text, ws))
    ex = LearningExample(workspace_id=draft.workspace_id, draft_id=draft.id, company_id=draft.company_id,
                         draft_kind=draft.kind.value, original_version_id=original.id,
                         edited_version_id=approved.id, signals=signals, stats=stats)
    db.add(ex)
    db.flush()
    return ex


# ---------------------------------------------------------------- proposing rules
@dataclass
class Candidate:
    key: str
    category: str
    examples: list[LearningExample]
    text: str
    evidence: dict


def _quote_list(items: list[str], limit: int = 3) -> str:
    out, seen = [], set()
    for s in items:
        n = _norm(s)
        if n and n not in seen:
            seen.add(n)
            out.append("“" + s.strip()[:160] + "”")
        if len(out) >= limit:
            break
    return "; ".join(out)


def _enough(examples: list[LearningExample]) -> bool:
    return len({e.draft_id for e in examples}) >= MIN_SUPPORT and len({e.company_id for e in examples}) >= MIN_SUPPORT


def _sig(e: LearningExample, key: str) -> dict | None:
    return next((s for s in e.signals if s["key"] == key), None)


def _text_for(key: str, exs: list[LearningExample]) -> str:
    n = len(exs)
    if key.startswith("length:"):
        tos = [s["detail"]["to"] for e in exs if (s := _sig(e, key))]
        ratios = [s["detail"]["to"] / s["detail"]["from"] for e in exs if (s := _sig(e, key)) and s["detail"]["from"]]
        w, pct = int(statistics.median(tos)), round(abs(1 - statistics.median(ratios)) * 100)
        if key == "length:shorter":
            return (f"Keep emails short. Reviewers cut the draft by a median of {pct}% in {n} approved emails; the "
                    f"approved emails had a median of {w} words. Stay at or under about {w} words before the "
                    "signature.")
        return (f"Reviewers added detail in {n} approved emails (median +{pct}%); the approved emails had a median of "
                f"{w} words. Aim for about {w} words, using only the evidence given.")
    tos = [s["detail"]["to"] for e in exs if (s := _sig(e, key))]
    what = {"subject": "the subject line", "opening": "the first sentence", "cta": "the closing ask"}[key]
    return (f"Reviewers rewrote {what} in {n} approved emails. Versions they approved: {_quote_list(tos)}. Write "
            f"{what} in that style. These are examples of style only: never reuse facts about other companies.")


def _phrase_candidates(examples: list[LearningExample]) -> list[Candidate]:
    support: dict[str, list[LearningExample]] = defaultdict(list)
    sentences: dict[uuid.UUID, list[str]] = {}
    for e in examples:
        s = _sig(e, "removed")
        if s:
            sentences[e.id] = s["detail"]["sentences"]
            for g in s["detail"]["ngrams"]:
                support[g].append(e)
    chosen: list[Candidate] = []
    for gram, exs in sorted(support.items(), key=lambda kv: (-len({e.company_id for e in kv[1]}), kv[0])):
        if len(chosen) >= MAX_PHRASE_PROPOSALS or not _enough(exs):
            continue
        if any(_contains(c.evidence["phrase"], gram) for c in chosen):
            continue
        phrase = _longest_common(gram, [s for e in exs for s in sentences[e.id] if _contains(_norm(s), gram)])
        if any(_contains(c.evidence["phrase"], phrase) or _contains(phrase, c.evidence["phrase"]) for c in chosen):
            continue
        text = (f"Do not write “{phrase}” or close variants: reviewers deleted it from {len(exs)} approved emails.")
        chosen.append(Candidate(key="phrase:" + phrase[:180], category="phrase", examples=exs, text=text,
                                evidence={"phrase": phrase}))
    return chosen


def _longest_common(gram: str, sents: list[str]) -> str:
    """Grow the 3-word run left and right while every sentence that contains it agrees."""
    g = gram.split()
    spans = []
    for s in sents:
        ws = words(s)
        for i in range(len(ws) - len(g) + 1):
            if ws[i:i + len(g)] == g:
                spans.append((ws, i, i + len(g)))
                break
    if not spans:
        return gram
    ref, ri, rj = spans[0]
    left = 0
    while ri - left - 1 >= 0 and all(i - left - 1 >= 0 and ws[i - left - 1] == ref[ri - left - 1]
                                     for ws, i, _ in spans):
        left += 1
    right = 0
    while rj + right < len(ref) and all(j + right < len(ws) and ws[j + right] == ref[rj + right] for ws, _, j in spans):
        right += 1
    return " ".join(ref[ri - left:rj + right])


def _contains(outer: str, inner: str) -> bool:
    return f" {inner} " in f" {outer} "


def candidates(examples: list[LearningExample]) -> list[Candidate]:
    out = []
    for key in ("length:shorter", "length:longer", "subject", "opening", "cta"):
        exs = [e for e in examples if _sig(e, key)]
        if _enough(exs):
            out.append(Candidate(key=key, category=key.split(":")[0], examples=exs, text=_text_for(key, exs),
                                 evidence={}))
    return out + _phrase_candidates(examples)


def _evidence(db: Session, c: Candidate) -> dict:
    names = {}
    for e in c.examples:
        if e.company_id not in names:
            co = db.get(Company, e.company_id)
            names[e.company_id] = co.display_name or co.domain
    items = []
    for e in c.examples[:10]:
        s = _sig(e, c.key if c.category != "phrase" else "removed")
        items.append({"example_id": str(e.id), "draft_id": str(e.draft_id), "company": names[e.company_id],
                      "detail": s["detail"] if s and c.category != "phrase"
                      else {"sentences": [x for x in (s or {}).get("detail", {}).get("sentences", [])
                                          if _contains(_norm(x), c.evidence.get("phrase", ""))][:2]}})
    return {**c.evidence, "count": len(c.examples), "companies": len(names), "examples": items}


def propose_rules(db: Session, workspace_id: uuid.UUID) -> list[LearningRule]:
    examples = db.scalars(select(LearningExample).where(LearningExample.workspace_id == workspace_id)
                          .order_by(LearningExample.created_at.desc()).limit(500)).all()
    created = []
    for c in candidates(list(examples)):
        versions = db.scalars(select(LearningRule).where(LearningRule.workspace_id == workspace_id,
                                                         LearningRule.rule_key == c.key)
                              .order_by(LearningRule.version.desc())).all()
        ids = [str(e.id) for e in c.examples]
        if versions and any(v.status == LearningRuleStatus.active for v in versions):
            continue
        open_ = next((v for v in versions if v.status == LearningRuleStatus.proposed), None)
        if open_ is not None:  # refresh the evidence of a rule still waiting for a decision
            open_.supporting_example_ids, open_.evidence = ids, _evidence(db, c)
            open_.body = open_.proposed_text = c.text[:MAX_RULE_CHARS]
            continue
        if versions:
            seen = {x for v in versions for x in v.supporting_example_ids}
            fresh = [e for e in c.examples if str(e.id) not in seen]
            if not _enough(fresh):
                continue
        r = LearningRule(workspace_id=workspace_id, rule_key=c.key,
                         version=(versions[0].version + 1) if versions else 1,
                         category=c.category, body=c.text[:MAX_RULE_CHARS], proposed_text=c.text[:MAX_RULE_CHARS],
                         status=LearningRuleStatus.proposed, supporting_example_ids=ids, evidence=_evidence(db, c))
        db.add(r)
        created.append(r)
    db.flush()
    return created


def learn_from_approval(db: Session, draft: EmailDraft, approved: DraftVersion) -> None:
    """Never blocks an approval: a learning error is logged and the approval goes ahead."""
    try:
        with db.begin_nested():
            if record_example(db, draft, approved) is not None:
                propose_rules(db, draft.workspace_id)
    except Exception:  # noqa: BLE001
        log.exception("learning from approval failed", extra={"context": {"draft_id": str(draft.id)}})


# ---------------------------------------------------------------- decisions (always a person)
class RuleConflict(Exception):
    pass


def _active_for(db: Session, rule: LearningRule) -> LearningRule | None:
    return db.scalar(select(LearningRule).where(LearningRule.workspace_id == rule.workspace_id,
                                                LearningRule.rule_key == rule.rule_key,
                                                LearningRule.status == LearningRuleStatus.active))


def _clean(text: str) -> str:
    t = " ".join(text.split())
    if len(t) < 10:
        raise RuleConflict("A rule needs at least 10 characters.")
    if len(t) > MAX_RULE_CHARS:
        raise RuleConflict(f"A rule can be at most {MAX_RULE_CHARS} characters.")
    return t


def activate(db: Session, rule: LearningRule, user_id, text: str | None = None) -> LearningRule:
    """Proposed → active, or retired → active again (rollback). Any other active version of the rule is retired."""
    if rule.status not in (LearningRuleStatus.proposed, LearningRuleStatus.retired):
        raise RuleConflict(f"A {rule.status.value} rule cannot be activated.")
    if text is not None and rule.status != LearningRuleStatus.proposed:
        raise RuleConflict("Only a proposed rule can be reworded on activation; use Revise for an active rule.")
    now = datetime.now(UTC)
    current = _active_for(db, rule)
    if current is not None and current.id != rule.id:
        current.status, current.retired_at = LearningRuleStatus.retired, now
        current.decision_reason = f"Replaced by version {rule.version}"
        db.flush()
    if text is not None:
        rule.body = _clean(text)
    rule.status, rule.activated_at, rule.retired_at = LearningRuleStatus.active, now, None
    rule.decided_by, rule.decided_at = user_id, now
    db.flush()
    return rule


def revise(db: Session, rule: LearningRule, user_id, text: str) -> LearningRule:
    """Rewording an active rule makes a new active version; the old one is retired and can be restored."""
    if rule.status != LearningRuleStatus.active:
        raise RuleConflict("Only an active rule can be revised.")
    body = _clean(text)
    if body == rule.body:
        raise RuleConflict("Nothing changed.")
    latest = db.scalar(select(LearningRule.version).where(LearningRule.workspace_id == rule.workspace_id,
                                                          LearningRule.rule_key == rule.rule_key)
                       .order_by(LearningRule.version.desc()).limit(1))
    now = datetime.now(UTC)
    rule.status, rule.retired_at, rule.decision_reason = LearningRuleStatus.retired, now, "Revised"
    db.flush()
    new = LearningRule(workspace_id=rule.workspace_id, rule_key=rule.rule_key, version=latest + 1,
                       category=rule.category, body=body, proposed_text=rule.proposed_text,
                       status=LearningRuleStatus.active, supporting_example_ids=rule.supporting_example_ids,
                       evidence=rule.evidence, decided_by=user_id, decided_at=now, activated_at=now)
    db.add(new)
    db.flush()
    return new


def retire(db: Session, rule: LearningRule, user_id, reason: str) -> LearningRule:
    if rule.status != LearningRuleStatus.active:
        raise RuleConflict("Only an active rule can be retired.")
    now = datetime.now(UTC)
    rule.status, rule.retired_at, rule.decided_by, rule.decided_at = LearningRuleStatus.retired, now, user_id, now
    rule.decision_reason = reason
    db.flush()
    return rule


def reject(db: Session, rule: LearningRule, user_id, reason: str) -> LearningRule:
    if rule.status != LearningRuleStatus.proposed:
        raise RuleConflict("Only a proposed rule can be rejected.")
    now = datetime.now(UTC)
    rule.status, rule.decided_by, rule.decided_at = LearningRuleStatus.rejected, user_id, now
    rule.decision_reason = reason
    db.flush()
    return rule


# ---------------------------------------------------------------- used by drafting
def active_rules(db: Session, workspace_id: uuid.UUID) -> list[LearningRule]:
    return list(db.scalars(select(LearningRule).where(LearningRule.workspace_id == workspace_id,
                                                      LearningRule.status == LearningRuleStatus.active)
                           .order_by(LearningRule.activated_at).limit(MAX_ACTIVE_RULES)))


def active_rule_texts(db: Session, workspace_id: uuid.UUID) -> list[str]:
    return [r.body for r in active_rules(db, workspace_id)]
