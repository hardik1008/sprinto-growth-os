"""Milestone 7: learning from reviewer edits. Rules are proposed only from repeated edits across companies, used
only once a person activates them, versioned, and reversible. Fixtures are test-only (example.com)."""

import uuid

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models import (
    Company,
    Contact,
    ContactRank,
    DraftKind,
    DraftStatus,
    DraftVersion,
    EmailDraft,
    LearningExample,
    LearningRule,
    LearningRuleStatus,
    Workspace,
)
from app.services.drafting.quality import content_hash
from app.services.learning import (  # noqa: F401
    compare,
    learn_from_approval,
    propose_rules,
    split_message,
)
from tests.test_drafting import ready  # noqa: F401

AGENT = ("Hi {name},\n\nI hope this finds you well and that the quarter is going smoothly. {co} is hiring a GRC "
         "engineer to lead its SOC 2 programme, which usually means months of evidence collection by hand. Sprinto "
         "automates evidence collection for SOC 2 and ISO 27001, so engineers stay on the product. Teams in your "
         "position often find the audit takes far longer than planned when evidence is gathered manually.\n\n"
         "Would you be open to a 30-minute call next week to see if this is relevant?")
EDITED = ("Hi {name},\n\n{co} is hiring a GRC engineer to lead its SOC 2 programme. Sprinto automates evidence "
          "collection for SOC 2 and ISO 27001.\n\nWorth a short call?")


def test_split_and_compare_find_each_kind_of_edit():
    p = split_message("Hi Asha,\n\nFirst point here. Second point here?\n")
    assert p.greeting == "Hi Asha," and p.opening == "First point here." and p.ask == "Second point here?"
    signals, stats = compare("first_touch", "SOC 2 at Acme", AGENT.format(name="Asha", co="Acme"),
                             "Your GRC hire", EDITED.format(name="Asha", co="Acme"))
    keys = {s["key"] for s in signals}
    assert {"length:shorter", "subject", "opening", "cta", "removed"} <= keys
    assert stats["words_to"] < stats["words_from"]
    removed = next(s for s in signals if s["key"] == "removed")["detail"]["ngrams"]
    assert "i hope this" in removed
    # Text the reviewer kept is never reported as removed.
    assert not any("grc engineer" in g for g in removed)


def test_follow_up_subject_is_not_a_signal_and_identical_text_gives_none():
    body = AGENT.format(name="A", co="B")
    assert compare("follow_up_1", "Re: x", body, "Re: y", body)[0] == []


# ---------------------------------------------------------------- DB helpers
def _ws(db) -> Workspace:
    ws = Workspace(name="Learning test", settings={"outreach": {"sender_name": "Test Sender"}})
    db.add(ws)
    db.flush()
    return ws


def _edit(db, ws, i: int, *, edited=EDITED, subject_to="Your GRC hire", kind=DraftKind.first_touch):
    co = Company(workspace_id=ws.id, domain=f"co{i}-{uuid.uuid4().hex[:6]}.example.com",
                 website_url=f"https://co{i}.example.com", display_name=f"Company {i}")
    db.add(co)
    db.flush()
    ct = Contact(workspace_id=ws.id, company_id=co.id, full_name=f"Person {i}", title="CTO", role_category="cto",
                 seniority="c_level", sources=[], score=80, score_breakdown=[], rank=ContactRank.primary,
                 rank_reason="test", email=f"p{i}-{uuid.uuid4().hex[:6]}@example.com")
    db.add(ct)
    db.flush()
    d = EmailDraft(workspace_id=ws.id, company_id=co.id, contact_id=ct.id, kind=kind, status=DraftStatus.needs_review)
    db.add(d)
    db.flush()
    versions = []
    for n, (author, subject, body) in enumerate([("agent", "SOC 2 at Company", AGENT), ("human", subject_to, edited)]):
        b = body.format(name=f"Person {i}", co=f"Company {i}")
        v = DraftVersion(draft_id=d.id, version_no=n + 1, contact_id=ct.id, to_email=ct.email, to_name=ct.full_name,
                         subject=subject, body_text=b, content_sha256=content_hash(ct.email, subject, b),
                         author=author, parent_version_id=versions[-1].id if versions else None)
        db.add(v)
        db.flush()
        versions.append(v)
    d.current_version_id, d.status = versions[-1].id, DraftStatus.approved
    learn_from_approval(db, d, versions[-1])
    return d


def _rules(db, ws):
    return {r.rule_key: r for r in db.scalars(select(LearningRule).where(LearningRule.workspace_id == ws.id))}


def test_no_rule_before_three_companies_then_proposals_with_evidence():
    db = get_sessionmaker()()
    ws = _ws(db)
    _edit(db, ws, 1)
    _edit(db, ws, 2)
    assert db.scalar(select(LearningExample.id).where(LearningExample.workspace_id == ws.id)) is not None
    assert _rules(db, ws) == {}  # two edits are not a pattern
    _edit(db, ws, 3)
    rules = _rules(db, ws)
    assert {"length:shorter", "subject", "opening", "cta"} <= set(rules)
    phrase = [k for k in rules if k.startswith("phrase:")]
    assert any("i hope this finds you well" in k for k in phrase)
    for r in rules.values():
        assert r.status == LearningRuleStatus.proposed and r.version == 1
        assert r.evidence["companies"] == 3 and len(r.supporting_example_ids) == 3
    assert "median" in rules["length:shorter"].body
    db.rollback()
    db.close()


def test_unchanged_approval_and_scheduling_drafts_teach_nothing():
    db = get_sessionmaker()()
    ws = _ws(db)
    for i in range(3):
        _edit(db, ws, i, edited=AGENT, subject_to="SOC 2 at Company")  # reviewer approved the agent text as-is
        _edit(db, ws, 10 + i, kind=DraftKind.scheduling)
    assert _rules(db, ws) == {}
    examples = db.scalars(select(LearningExample).where(LearningExample.workspace_id == ws.id)).all()
    assert all(e.signals == [] for e in examples) and all(e.draft_kind != "scheduling" for e in examples)
    db.rollback()
    db.close()


def _seed_rules(client, owner_ws_name="Test Workspace"):
    db = get_sessionmaker()()
    ws = db.scalar(select(Workspace).where(Workspace.name == owner_ws_name))
    ws.settings = {"outreach": {"sender_name": "Test Sender"}}
    for i in range(3):
        _edit(db, ws, i)
    db.commit()
    return db, ws


def test_activate_revise_rollback_retire_and_reject_through_the_api(client, owner):
    db, ws = _seed_rules(client)
    data = client.get("/api/learning").json()
    assert data["stats"]["edited_examples"] == 3 and data["stats"]["active_rules"] == 0
    by = {r["rule_key"]: r for r in data["rules"]}
    length = by["length:shorter"]

    # Activation with a person's wording; the engine's text is kept for the record.
    r = client.post(f"/api/learning/rules/{length['id']}/activate", json={"text": "Keep emails under 60 words."})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active" and r.json()["edited"] is True
    from app.services.learning import active_rule_texts
    db.expire_all()
    assert active_rule_texts(db, ws.id) == ["Keep emails under 60 words."]

    # Revising makes version 2 and retires version 1; activating version 1 rolls back.
    v2 = client.post(f"/api/learning/rules/{length['id']}/revise", json={"text": "Keep emails under 70 words."}).json()
    assert v2["version"] == 2 and v2["status"] == "active"
    db.expire_all()
    assert active_rule_texts(db, ws.id) == ["Keep emails under 70 words."]
    back = client.post(f"/api/learning/rules/{length['id']}/activate", json={})
    assert back.status_code == 200 and back.json()["version"] == 1
    db.expire_all()
    assert active_rule_texts(db, ws.id) == ["Keep emails under 60 words."]
    assert db.get(LearningRule, uuid.UUID(v2["id"])).status == LearningRuleStatus.retired

    # Retire switches it off entirely.
    assert client.post(f"/api/learning/rules/{length['id']}/retire", json={"reason": "Too strict"}).status_code == 200
    db.expire_all()
    assert active_rule_texts(db, ws.id) == []

    # Reject: not proposed again from the same evidence, only from three new companies.
    subj = by["subject"]
    assert client.post(f"/api/learning/rules/{subj['id']}/reject", json={"reason": "Not a pattern"}).status_code == 200
    assert client.post(f"/api/learning/rules/{subj['id']}/activate", json={}).status_code == 409
    client.post("/api/learning/recompute")
    db.expire_all()
    subj_versions = db.scalars(select(LearningRule).where(LearningRule.workspace_id == ws.id,
                                                          LearningRule.rule_key == "subject")).all()
    assert [v.status for v in subj_versions] == [LearningRuleStatus.rejected]
    for i in range(3, 6):
        _edit(db, ws, i)
    db.commit()
    subj_versions = db.scalars(select(LearningRule).where(LearningRule.workspace_id == ws.id,
                                                          LearningRule.rule_key == "subject")
                               .order_by(LearningRule.version)).all()
    assert [(v.version, v.status) for v in subj_versions] == [(1, LearningRuleStatus.rejected),
                                                              (2, LearningRuleStatus.proposed)]
    db.close()


def test_rule_text_limits_and_audit(client, owner):
    db, ws = _seed_rules(client)
    rid = client.get("/api/learning").json()["rules"][0]["id"]
    assert client.post(f"/api/learning/rules/{rid}/activate", json={"text": "short"}).status_code == 409
    assert client.post(f"/api/learning/rules/{rid}/activate", json={"text": "x" * 650}).status_code == 409
    assert client.post(f"/api/learning/rules/{rid}/activate", json={"text": "x" * 800}).status_code == 422
    assert client.post(f"/api/learning/rules/{rid}/activate", json={}).status_code == 200
    audit = client.get("/api/audit?action=learning.rule_activated").json()
    items = audit["items"] if isinstance(audit, dict) else audit
    assert items and items[0]["action"] == "learning.rule_activated"
    db.close()


def test_drafting_uses_and_records_only_active_rules(client, owner):
    from app.services.drafting.agent import generate
    from tests.test_drafting import FakeDraftLLM

    db, ws = _seed_rules(client)
    rules = client.get("/api/learning").json()["rules"]
    active = next(r for r in rules if r["rule_key"] == "cta")
    client.post(f"/api/learning/rules/{active['id']}/activate", json={"text": "End with one short question."})
    db.expire_all()
    d = db.scalar(select(EmailDraft).where(EmailDraft.workspace_id == ws.id).limit(1))
    d.brief = {"company": "Company 0", "angle": "test", "hooks": [], "subject": "x"}
    llm = FakeDraftLLM()
    v = generate(db, d, llm, run=None, rec=None)
    prompts = [p for t, p in llm.prompts if t == "email_draft"]
    assert prompts, "the drafting model was called"
    assert "End with one short question." in prompts[0]
    assert all(r["text"] not in prompts[0] for r in rules if r["status"] == "proposed")
    assert v.learning_rule_ids == [active["id"]]
    db.rollback()
    db.close()


def test_approving_an_edited_draft_records_an_example(client, ready):  # noqa: F811
    from tests.test_drafting import _draft, _setup_outreach

    _setup_outreach(client)
    did = _draft(client, *ready)
    v1 = client.get(f"/api/drafts/{did}").json()["versions"][0]
    body = v1["body_text"].replace("Would a 30-minute call next week be useful?", "Open to a quick chat?")
    r = client.post(f"/api/drafts/{did}/edit", json={"base_version_id": v1["id"], "subject": "Your GRC hire",
                                                       "body_text": body, "note": "tone"})
    assert r.status_code == 200, r.text
    v2 = r.json()["versions"][0] if r.json()["versions"][0]["version_no"] == 2 else r.json()["versions"][-1]
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": v2["id"], "override_reason": "Reviewed by hand"})
    assert r.status_code == 200, r.text
    data = client.get("/api/learning").json()
    assert data["stats"]["edited_examples"] == 1
    keys = {s["key"] for s in data["examples"][0]["signals"]}
    assert {"subject", "cta"} <= keys
    assert data["rules"] == []  # one edit is not a pattern
