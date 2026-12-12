"""Milestone 4: personalisation brief, drafting, quality rubric and hard failures, immutable versions and
hash-bound approvals. Fixtures are test-only (example.com) and never reach the application database."""

import re

import pytest
from sqlalchemy import select, text

from app.db.session import get_sessionmaker
from app.integrations.base import ProviderResult, UsageInfo
from app.models import Contact, EmailStatus
from app.services.drafting.agent import ClaimOut as DClaim
from app.services.drafting.agent import DraftOut, JudgeOut, run_drafting
from app.services.drafting.quality import (
    DraftUnderTest,
    JudgeVerdict,
    content_hash,
    evaluate,
)
from app.services.people.discovery import PeopleDeps, run_people_discovery
from app.services.research.pipeline import ResearchDeps, run_company_research
from tests.test_people import PEOPLE_SITE, FakeFinder, FakePeopleLLM, FakeVerifier
from tests.test_research import FakeFetcher, _import

GOOD = ("Hi Rahul,\n\nAcme Example's security page says the team is working towards SOC 2 Type II and ISO 27001, "
        "and it is hiring a GRC security engineer to lead that programme.\n\nRunning two audits in parallel tends "
        "to pull engineers into evidence collection for months. Sprinto automates evidence collection for SOC 2 and "
        "ISO 27001, so the engineering team stays on the product.\n\nWould a 30-minute call next week be useful?")
BAD = ("Hi Rahul,\n\nI hope this finds you well! As we discussed, Sprinto is a revolutionary platform that cut audit "
       "time by 80% for 500 companies.\n\nCan we talk? Are you free Monday?")
TOP = JudgeVerdict("specific_evidence_role", "documented_trigger_to_pain", "one_approved_point", "about_them_specific",
                   [], [], False)


def _dut(body=GOOD, **kw):
    base = dict(to_email="rahul@example.com", contact_email="rahul@example.com", contact_first_name="Rahul",
                subject="SOC 2 and ISO 27001 at Acme Example", body=body,
                claims=[{"text": "Working towards SOC 2 Type II and ISO 27001", "refs": ["E1"]},
                        {"text": "Hiring a GRC security engineer", "refs": ["E2"]},
                        {"text": "Sprinto automates evidence collection", "refs": ["P1"]}],
                evidence={"E1": 'Pursuing SOC 2 Type II and ISO 27001 — "working towards SOC 2 Type II and ISO 27001"',
                          "E2": "Hiring a GRC security engineer"},
                product_claims={"P1": "Evidence: Sprinto automates evidence collection for SOC 2 and ISO 27001"})
    base.update(kw)
    return DraftUnderTest(**base)


# ---------------------------------------------------------------- quality rules
def test_good_draft_scores_full_marks():
    q = evaluate(_dut(), TOP)
    assert q.hard_failures == [] and q.score == 100 and q.passes


def test_bad_draft_fails_on_every_rule():
    q = evaluate(_dut(BAD, claims=[{"text": "cut audit time by 80%", "refs": []}]), TOP)
    codes = {f["code"] for f in q.hard_failures}
    assert {"unsupported_claim", "fake_personalisation"} <= codes
    assert any("80%" in f["detail"] for f in q.hard_failures)  # invented number
    by = {r["key"]: r for r in q.breakdown}
    assert by["brand_voice"]["score"] == 0 and by["opening"]["score"] == 0
    assert by["cta"]["score"] == 0  # two questions
    assert not q.passes


@pytest.mark.parametrize("phrase", ["since you are failing your audit", "you're not compliant yet",
                                    "you don't have SOC 2", "your security is weak"])
def test_compliance_assumptions_are_hard_failures(phrase):
    q = evaluate(_dut(GOOD.replace("Running two audits", f"Given {phrase}, running two audits")), TOP)
    assert any(f["code"] == "compliance_assumption" for f in q.hard_failures)


def test_wrong_person_and_wrong_recipient():
    q = evaluate(_dut(GOOD.replace("Hi Rahul", "Hi Anita"), to_email="someone@example.com"), TOP)
    assert {"wrong_person", "wrong_recipient"} <= {f["code"] for f in q.hard_failures}
    # no address yet is left to the recipient gate, so the model is not asked to fix it
    assert "wrong_recipient" not in {f["code"] for f in evaluate(_dut(GOOD, to_email=None), TOP).hard_failures}


def test_claim_citing_unknown_ref_or_unapproved_statement():
    q = evaluate(_dut(claims=[{"text": "x", "refs": ["E9"]}, {"text": "y", "refs": ["P7"]}]), TOP)
    assert sum(f["code"] == "unsupported_claim" for f in q.hard_failures) == 2
    judged = JudgeVerdict(*TOP.__dict__.values())
    judged.unapproved_product_statements = ["Sprinto is SOC 2 certified in a week"]
    assert any(f["code"] == "false_product_claim" for f in evaluate(_dut(), judged).hard_failures)


def test_conciseness_bands():
    long_body = GOOD + " " + " ".join(["More detail here."] * 40)
    assert {r["key"]: r for r in evaluate(_dut(long_body), TOP).breakdown}["conciseness"]["score"] == 0


def test_opening_about_us_is_capped():
    body = GOOD.replace("Acme Example's security page says", "We noticed Acme Example's security page says")
    assert {r["key"]: r for r in evaluate(_dut(body), TOP).breakdown}["opening"]["score"] == 3


def test_generic_draft_copied_across_companies_fails_uniqueness():
    q = evaluate(_dut(other_drafts=[GOOD.replace("Rahul", "Priya")]), TOP)
    assert any("other companies' drafts" in f["detail"] for f in q.hard_failures)
    by = {r["key"]: r for r in q.breakdown}
    assert by["opening"]["score"] <= 3


def test_judge_unavailable_scores_only_code_dimensions():
    q = evaluate(_dut(), None)
    assert q.score == 40 and not q.passes  # factual 25 + conciseness, CTA, voice 5 each; judged dims not counted
    assert all(r["score"] is None for r in q.breakdown if r["method"] == "judge")


def test_hash_changes_with_any_byte():
    h = content_hash("a@example.com", "S", "Body")
    assert h != content_hash("a@example.com", "S", "Body.") and h != content_hash("b@example.com", "S", "Body")
    assert h == content_hash("A@Example.com ", "S", "Body")


# ---------------------------------------------------------------- fakes for the full flow
class FakeDraftLLM(FakePeopleLLM):
    def __init__(self, bodies=(GOOD,), judge=TOP):
        super().__init__()
        self.bodies = list(bodies)
        self.judge = judge

    def structured(self, *, system, prompt, schema, task):
        if schema is DraftOut:
            self.prompts.append((task, prompt))
            refs = dict((c, r) for r, c in re.findall(r"^(E\d+): (.*?) — ", prompt, re.M))
            pick = lambda c: [refs[c]] if c in refs else []  # noqa: E731
            body = self.bodies.pop(0) if len(self.bodies) > 1 else self.bodies[0]
            claims = ([DClaim(text="cut audit time by 80%", refs=[])] if body == BAD else [
                DClaim(text="Working towards SOC 2 Type II and ISO 27001",
                       refs=pick("Pursuing SOC 2 Type II and ISO 27001")),
                DClaim(text="Hiring a GRC security engineer", refs=pick("Hiring a GRC security engineer")),
                DClaim(text="Sprinto automates evidence collection", refs=["P1"])])
            return ProviderResult(True, self.key, usage=UsageInfo(task, {}), data=DraftOut(
                subject="SOC 2 and ISO 27001 at Acme Example", greeting_name="Rahul", message=body, claims=claims))
        if schema is JudgeOut:
            self.prompts.append((task, prompt))
            j = self.judge
            return ProviderResult(True, self.key, usage=UsageInfo(task, {}), data=JudgeOut(
                personalisation=j.personalisation, problem_relevance=j.problem_relevance, positioning=j.positioning,
                opening=j.opening, unsupported_claim_indexes=[], unapproved_product_statements=[],
                implies_prior_contact=False, notes=""))
        return super().structured(system=system, prompt=prompt, schema=schema, task=task)


@pytest.fixture
def ready(client, owner, monkeypatch):
    """A researched company with a primary contact whose address the (fake) provider verified."""
    cid = _import(client)
    client.put("/api/integrations/openai", json={"values": {"api_key": "sk-test-not-real"}})
    q = {"research": [], "people": [], "draft": []}
    monkeypatch.setattr("app.jobs.enqueue_research", lambda r: q["research"].append(r))
    monkeypatch.setattr("app.jobs.enqueue_people", lambda r: q["people"].append(r))
    monkeypatch.setattr("app.jobs.enqueue_draft", lambda r: q["draft"].append(r))
    client.post(f"/api/companies/{cid}/research")
    db = get_sessionmaker()()
    run_company_research(db, q["research"][0], ResearchDeps(llm=FakeDraftLLM(), search=None,
                                                            fetcher=FakeFetcher(PEOPLE_SITE)))
    client.post(f"/api/companies/{cid}/contacts/discover")
    run_people_discovery(db, q["people"][0], PeopleDeps(
        llm=FakeDraftLLM(), search=None, fetcher=FakeFetcher(PEOPLE_SITE),
        email_finders=[FakeFinder()], email_verifier=FakeVerifier("valid")))
    db.close()
    return cid, q


def _setup_outreach(client):
    r = client.put("/api/workspace/outreach", json={"sender_name": "Test Sender", "sender_title": "Growth",
                                                    "opt_out_line": "Reply 'no' and I will not email again."})
    assert r.status_code == 200, r.text
    r = client.post("/api/claims", json={"kind": "product_claim", "title": "Evidence",
                                         "statement": "Sprinto automates evidence collection for SOC 2 and ISO 27001"})
    assert r.status_code == 201


def _draft(client, cid, q, llm=None):
    r = client.post(f"/api/companies/{cid}/drafts")
    assert r.status_code == 202, r.text
    db = get_sessionmaker()()
    run_drafting(db, q["draft"][-1], llm or FakeDraftLLM())
    db.close()
    return r.json()["draft_id"]


# ---------------------------------------------------------------- flow
def test_drafting_requires_sender_and_approved_claims(client, ready):
    cid, q = ready
    r = client.post(f"/api/companies/{cid}/drafts")
    assert r.status_code == 409 and "sender" in r.json()["detail"]
    client.put("/api/workspace/outreach", json={"sender_name": "Test Sender"})
    r = client.post(f"/api/companies/{cid}/drafts")
    assert r.status_code == 409 and "approved Sprinto statement" in r.json()["detail"]


def test_draft_review_approve_edit_cycle(client, ready):
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q)
    d = client.get(f"/api/drafts/{did}").json()
    v1 = d["versions"][0]
    assert d["status"] == "needs_review" and v1["quality_score"] == 100 and v1["hard_failures"] == []
    assert v1["to_email"] == "rahul@example.com" and v1["body_text"].endswith("Reply 'no' and I will not email again.")
    assert "Test Sender" in v1["body_text"] and d["brief"]["hooks"]
    assert all(h["excerpt"] for h in d["brief"]["hooks"])
    assert d["recipient_gate"]["verdict"] == "ok"

    # stale base version is refused
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 409
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": v1["id"]})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["approval_valid"]

    # editing invalidates the approval
    edited = v1["body_text"].replace("next week", "this week")
    r = client.post(f"/api/drafts/{did}/edit", json={"base_version_id": v1["id"], "subject": v1["subject"],
                                                     "body_text": edited})
    d = r.json()
    assert r.status_code == 200 and d["status"] == "needs_review" and not d["approval_valid"]
    assert d["approval_state"].startswith("Approval invalidated by an edit")
    v2 = d["versions"][0]
    assert v2["version_no"] == 2 and v2["author"] == "human" and v2["content_sha256"] != v1["content_sha256"]
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": v2["id"]})
    assert r.json()["approval_valid"]

    # versions are immutable in the database itself
    db = get_sessionmaker()()
    with pytest.raises(Exception, match="immutable"):
        db.execute(text("UPDATE draft_versions SET subject = 'x'"))
        db.commit()
    db.rollback()
    db.close()

    audit = [a["action"] for a in client.get("/api/audit").json()["items"]]
    assert {"draft.approved", "draft.edited", "draft.generated"} <= set(audit)


def test_failing_draft_is_regenerated_then_reviewed(client, ready):
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q, llm=FakeDraftLLM(bodies=[BAD, GOOD]))
    d = client.get(f"/api/drafts/{did}").json()
    assert [v["version_no"] for v in d["versions"]] == [2, 1]
    assert d["versions"][1]["hard_failures"] and d["versions"][0]["hard_failures"] == []
    assert d["current"]["version_no"] == 2


def test_hard_failures_and_unverified_recipient_need_a_reason(client, ready):
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q, llm=FakeDraftLLM(bodies=[BAD]))
    d = client.get(f"/api/drafts/{did}").json()
    assert len(d["versions"]) == 3 and d["versions"][0]["hard_failures"]  # first try + 2 regenerations
    vid = d["versions"][0]["id"]
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": vid})
    assert r.status_code == 409 and "hard failure" in r.json()["detail"]
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": vid, "override_reason": "Reviewed and accepted"})
    assert r.status_code == 200 and r.json()["versions"][0]["approval"]["override_reason"]


def test_blocked_and_catch_all_recipients(client, ready):
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q)
    db = get_sessionmaker()()
    c = db.scalar(select(Contact).where(Contact.email == "rahul@example.com"))
    c.email_status = EmailStatus.catch_all
    db.commit()
    vid = client.get(f"/api/drafts/{did}").json()["versions"][0]["id"]
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": vid})
    assert r.status_code == 409 and "catch all" in r.json()["detail"]
    c.email_status = EmailStatus.invalid
    db.commit()
    db.close()
    r = client.post(f"/api/drafts/{did}/approve", json={"version_id": vid, "override_reason": "I accept the risk"})
    assert r.status_code == 409 and "cannot be approved" in r.json()["detail"]


def test_change_recipient_reject_and_regenerate(client, ready):
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q)
    d = client.get(f"/api/drafts/{did}").json()
    anita = next(a for a in d["alternatives"] if a["full_name"] == "Anita Rao")
    r = client.post(f"/api/drafts/{did}/recipient", json={"base_version_id": d["versions"][0]["id"],
                                                          "contact_id": anita["id"]})
    d = r.json()
    assert r.status_code == 200 and d["contact"]["full_name"] == "Anita Rao"
    assert d["versions"][0]["body_text"].startswith("Hi Anita,")
    # Anita has no address yet: not a content failure, but the recipient gate blocks approval
    assert not any(f["code"] == "wrong_recipient" for f in d["versions"][0]["hard_failures"])
    assert d["recipient_gate"]["verdict"] == "blocked"

    r = client.post(f"/api/drafts/{did}/regenerate", json={"instruction": "Shorter"})
    assert r.status_code == 202 and len(q["draft"]) == 2
    db = get_sessionmaker()()
    run_drafting(db, q["draft"][-1], FakeDraftLLM())
    db.close()
    r = client.post(f"/api/drafts/{did}/reject", json={"reason": "Not the right moment"})
    assert r.json()["status"] == "rejected" and r.json()["rejected_reason"] == "Not the right moment"


def test_review_queue_lists_drafts(client, ready):
    cid, q = ready
    _setup_outreach(client)
    _draft(client, cid, q)
    again = client.post(f"/api/companies/{cid}/drafts").json()
    assert again["created"] is False  # one open first-touch draft per company
    listed = client.get("/api/drafts?status=needs_review").json()
    assert len(listed["items"]) == 1 and listed["counts"]["needs_review"] == 1
    item = listed["items"][0]
    assert item["company"]["domain"] == "example.com" and item["current"]["quality_score"] == 100


