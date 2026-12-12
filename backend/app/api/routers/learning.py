"""Learning Lab (Agent 16): reviewer edits, proposed rules, and human decisions on them."""

from __future__ import annotations

import uuid
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, Member, Operator, request_context
from app.models import (
    Company,
    DraftKind,
    DraftVersion,
    EmailDraft,
    LearningExample,
    LearningRule,
    LearningRuleStatus,
    User,
)
from app.services import learning
from app.services.audit import RequestContext, record_audit

router = APIRouter(tags=["learning"])


def rule_dict(db, r: LearningRule) -> dict:
    who = db.get(User, r.decided_by) if r.decided_by else None
    used = db.scalar(select(func.count()).select_from(DraftVersion).where(
        DraftVersion.learning_rule_ids.contains([str(r.id)])))
    return {"id": str(r.id), "rule_key": r.rule_key, "version": r.version, "category": r.category, "text": r.body,
            "proposed_text": r.proposed_text, "edited": r.body != r.proposed_text, "status": r.status,
            "evidence": r.evidence, "support": len(r.supporting_example_ids), "decided_by": who.full_name if who else None,
            "decided_at": r.decided_at, "decision_reason": r.decision_reason, "activated_at": r.activated_at,
            "retired_at": r.retired_at, "created_at": r.created_at, "used_in_versions": used}


@router.get("/learning")
def overview(member: Member, db: DB) -> dict:
    ws = member.workspace_id
    rules = db.scalars(select(LearningRule).where(LearningRule.workspace_id == ws)
                       .order_by(LearningRule.rule_key, LearningRule.version.desc())).all()
    examples = db.scalars(select(LearningExample).where(LearningExample.workspace_id == ws)
                          .order_by(LearningExample.created_at.desc()).limit(50)).all()
    approved = db.scalar(select(func.count(func.distinct(EmailDraft.id))).where(
        EmailDraft.workspace_id == ws, EmailDraft.kind != DraftKind.scheduling,
        EmailDraft.status.in_(("approved", "sent")))) or 0
    total_examples = db.scalar(select(func.count()).select_from(LearningExample)
                               .where(LearningExample.workspace_id == ws)) or 0
    signal_counts: Counter = Counter()
    for (sigs,) in db.execute(select(LearningExample.signals).where(LearningExample.workspace_id == ws)):
        signal_counts.update({s["category"] for s in sigs})
    names: dict = {}

    def company(cid):
        if cid not in names:
            c = db.get(Company, cid)
            names[cid] = c.display_name or c.domain
        return names[cid]

    return {
        "min_support": learning.MIN_SUPPORT, "max_active": learning.MAX_ACTIVE_RULES,
        "stats": {"approved_drafts": approved, "edited_examples": total_examples,
                  "signals": dict(signal_counts),
                  "active_rules": sum(1 for r in rules if r.status == LearningRuleStatus.active),
                  "proposed_rules": sum(1 for r in rules if r.status == LearningRuleStatus.proposed)},
        "rules": [rule_dict(db, r) for r in rules],
        "examples": [{"id": str(e.id), "draft_id": str(e.draft_id), "company": company(e.company_id),
                      "kind": e.draft_kind, "signals": [{"key": s["key"], "category": s["category"]} for s in e.signals],
                      "stats": e.stats, "created_at": e.created_at} for e in examples],
    }


def _rule(db, member, rule_id: uuid.UUID) -> LearningRule:
    r = db.scalar(select(LearningRule).where(LearningRule.id == rule_id, LearningRule.workspace_id == member.workspace_id)
                  .with_for_update())
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found")
    return r


class ActivateIn(BaseModel):
    text: str | None = Field(default=None, max_length=learning.MAX_RULE_CHARS + 100)


class TextIn(BaseModel):
    text: str = Field(min_length=10, max_length=learning.MAX_RULE_CHARS + 100)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def _decide(db, member, ctx, rule: LearningRule, action: str, fn) -> dict:
    before = {"status": rule.status.value, "text": rule.body, "version": rule.version}
    try:
        result = fn()
    except learning.RuleConflict as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    if action == "learning.rule_activated":
        active = learning.active_rules(db, member.workspace_id)
        if len(active) > learning.MAX_ACTIVE_RULES or result.id not in {r.id for r in active}:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"At most {learning.MAX_ACTIVE_RULES} rules can be active. Retire one first.")
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action=action,
                 entity_type="learning_rule", entity_id=result.id, before=before,
                 after={"status": result.status.value, "text": result.body, "version": result.version,
                        "rule_key": result.rule_key}, ctx=ctx)
    db.commit()
    return rule_dict(db, result)


@router.post("/learning/rules/{rule_id}/activate")
def activate(rule_id: uuid.UUID, body: ActivateIn, member: Operator, db: DB,
             ctx: RequestContext = Depends(request_context)) -> dict:
    r = _rule(db, member, rule_id)
    if r.status != LearningRuleStatus.active and len(learning.active_rules(db, member.workspace_id)) >= \
            learning.MAX_ACTIVE_RULES and learning._active_for(db, r) is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"At most {learning.MAX_ACTIVE_RULES} rules can be active. Retire one first.")
    return _decide(db, member, ctx, r, "learning.rule_activated",
                   lambda: learning.activate(db, r, member.user_id, body.text))


@router.post("/learning/rules/{rule_id}/revise")
def revise(rule_id: uuid.UUID, body: TextIn, member: Operator, db: DB,
           ctx: RequestContext = Depends(request_context)) -> dict:
    r = _rule(db, member, rule_id)
    return _decide(db, member, ctx, r, "learning.rule_revised", lambda: learning.revise(db, r, member.user_id, body.text))


@router.post("/learning/rules/{rule_id}/retire")
def retire(rule_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
           ctx: RequestContext = Depends(request_context)) -> dict:
    r = _rule(db, member, rule_id)
    return _decide(db, member, ctx, r, "learning.rule_retired",
                   lambda: learning.retire(db, r, member.user_id, body.reason))


@router.post("/learning/rules/{rule_id}/reject")
def reject(rule_id: uuid.UUID, body: ReasonIn, member: Operator, db: DB,
           ctx: RequestContext = Depends(request_context)) -> dict:
    r = _rule(db, member, rule_id)
    return _decide(db, member, ctx, r, "learning.rule_rejected",
                   lambda: learning.reject(db, r, member.user_id, body.reason))


@router.post("/learning/recompute")
def recompute(member: Operator, db: DB) -> dict:
    created = learning.propose_rules(db, member.workspace_id)
    db.commit()
    return {"proposed": len(created)}
