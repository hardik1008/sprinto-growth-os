"""Milestone 3: buying intent (Agent 5), decision-makers (Agent 6), email discovery/verification (Agent 7).
All fixtures are test-only (example.com) and are never seeded into the application database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.integrations.base import ProviderResult, SearchHit, UsageInfo
from app.integrations.providers.email import FoundEmail
from app.models import (
    AgentRun,
    Company,
    CompanyStatus,
    Contact,
    ContactRank,
    ContactVerification,
    EmailStatus,
    IntentAssessment,
    RunStatus,
    Suppression,
    SuppressionReason,
)
from app.services.people.discovery import (
    AGENT,
    PeopleDeps,
    PeopleOut,
    PersonOut,
    run_people_discovery,
)
from app.services.research.pipeline import ResearchDeps, run_company_research
from app.services.scoring.contact import (
    Candidate,
    SourceRef,
    rank_contacts,
    role_category,
    score_contact,
    seniority,
)
from tests.test_research import SITE, FakeFetcher, FakeLLM, _company_and_run, _import

NOW = datetime.now(UTC)


# ---------------------------------------------------------------- title rules
@pytest.mark.parametrize("title,cat,sen", [
    ("Chief Information Security Officer", "security_owner", "c_level"),
    ("CISO", "security_owner", "c_level"),
    ("Head of Security and Compliance", "security_owner", "head_director"),
    ("Director, Compliance", "security_owner", "head_director"),
    ("GRC Lead", "security_owner", "head_director"),
    ("Chief Technology Officer", "technology_leader", "c_level"),
    ("VP Engineering", "technology_leader", "vp"),
    ("Co-founder and CEO", "founder_ceo", "c_level"),
    ("DevOps Manager", "adjacent", "manager"),
    ("Head of Marketing", "unrelated", "head_director"),
    ("Account Executive", "unrelated", "ic"),
    ("COO", "unrelated", "c_level"),
    ("Director ejecutivo y cofundador", "founder_ceo", "c_level"),
])
def test_title_classification(title, cat, sen):
    assert role_category(title) == cat and seniority(title) == sen


def _src(category="official_page", published=None, retrieved=NOW):
    return SourceRef(category=category, reliability=Decimal("1.0"), retrieved_at=retrieved, published_at=published,
                     excerpt="x")


def test_contact_score_follows_rubric():
    cs = score_contact(Candidate("Anita Rao", "Head of Security", [_src()]), "mid")
    by = {r["key"]: r["score"] for r in cs.breakdown}
    assert by == {"problem_ownership": 35, "authority": 12, "seniority": 9, "stage_relevance": 10,
                  "current_employment": 10, "identity_confidence": 5}
    assert cs.total == 81


def test_third_party_old_source_scores_low_identity_and_employment():
    old = _src("search_snippet", published=NOW - timedelta(days=500))
    cs = score_contact(Candidate("Sam Lee", "CTO", [old]), None)
    by = {r["key"]: r["score"] for r in cs.breakdown}
    assert by["identity_confidence"] == 3 and by["current_employment"] == 2 and by["stage_relevance"] == 5


def test_founder_at_large_company_is_not_owner():
    cs = score_contact(Candidate("A B", "Founder & CEO", [_src()]), "large")
    assert cs.breakdown[0]["score"] == 15 and cs.breakdown[3]["score"] == 0


def test_ranking_rules():
    people = {
        "cto": score_contact(Candidate("C T", "CTO", [_src()]), "mid"),
        "sec": score_contact(Candidate("S E", "Head of Security", [_src()]), "mid"),
        "gone": score_contact(Candidate("G O", "CISO", [_src()], departed=True), "mid"),
        "snippet_only": score_contact(Candidate("S N", "Marketing Manager", [_src("search_snippet")]), "mid"),
    }
    ranks = {k: r for k, r, _ in rank_contacts(list(people.items()))}
    assert ranks == {"cto": "primary", "sec": "alternative", "gone": "rejected", "snippet_only": "rejected"}


def test_senior_role_without_ownership_is_never_chosen():
    cmo = score_contact(Candidate("C M", "Chief Marketing Officer", [_src()]), "mid")
    assert cmo.total >= 50
    assert [r for _, r, _ in rank_contacts([("cmo", cmo)])] == ["rejected"]


def test_no_one_above_threshold_means_no_primary():
    weak = score_contact(Candidate("M K", "Marketing Manager", [_src()]), "mid")
    assert [r for _, r, _ in rank_contacts([("m", weak)])] == ["rejected"]


# ---------------------------------------------------------------- intent (Agent 5)
def test_research_run_records_buying_intent():
    db, company, run = _company_and_run()
    run_company_research(db, run.id, ResearchDeps(llm=FakeLLM(), search=None, fetcher=FakeFetcher(SITE)))
    db.expire_all()
    intent = db.scalar(select(IntentAssessment).where(IntentAssessment.company_id == company.id))
    sig = {s["key"]: s for s in intent.signals}
    assert sig["explicit_requirement"]["score"] == 30.0
    assert sig["security_hiring"]["score"] == 14.3  # careers page reliability 0.95
    assert sig["funding_trigger"]["score"] == 2.5  # March 2025 round is older than 12 months: halved
    assert sig["audit_preparation"]["status"] == "unknown"  # unknown is not zero
    assert float(intent.total_score) == 46.8 and intent.known_max == 50
    assert intent.band == "medium" and intent.top_trigger == "explicit_requirement"
    db.close()


def test_intent_failure_does_not_fail_qualification():
    class NoIntentLLM(FakeLLM):
        def structured(self, *, system, prompt, schema, task):
            if schema.__name__ == "IntentOut":
                return ProviderResult(False, self.key, error="rate limited")
            return super().structured(system=system, prompt=prompt, schema=schema, task=task)

    db, company, run = _company_and_run()
    run_company_research(db, run.id, ResearchDeps(llm=NoIntentLLM(), search=None, fetcher=FakeFetcher(SITE)))
    db.expire_all()
    assert db.get(AgentRun, run.id).status == RunStatus.succeeded
    assert db.scalar(select(IntentAssessment)) is None
    db.close()


# ---------------------------------------------------------------- discovery (Agent 6)
PEOPLE_SITE = {**SITE, "/team": """<html><body><h1>Our team</h1>
    <p>Rahul Mehta, Chief Technology Officer, leads engineering.</p>
    <p>Anita Rao, Head of Security and Compliance, runs our trust programme.</p>
    <p>Priya Sharma, Co-founder and CEO.</p>
    <p>Vik Das, former VP Engineering, now advises the team.</p>
    <p>Join us: write to Jane Roe of Partner Corp, Head of Sales.</p></body></html>"""}

PEOPLE = [
    ("Rahul Mehta", "Chief Technology Officer", "Rahul Mehta, Chief Technology Officer, leads engineering", False),
    ("Anita Rao", "Head of Security and Compliance", "Anita Rao, Head of Security and Compliance", False),
    ("Priya Sharma", "Co-founder and CEO", "Priya Sharma, Co-founder and CEO", False),
    ("Vik Das", "VP Engineering", "Vik Das, former VP Engineering", False),  # departed: code reads "former"
    ("Imaginary Person", "CISO", "Imaginary Person, CISO", False),  # not in the source
    ("Priya Sharma", "Chief Information Security Officer", "Priya Sharma, Co-founder and CEO", False),  # title upgraded
]


class FakePeopleLLM(FakeLLM):
    def structured(self, *, system, prompt, schema, task):
        if schema is not PeopleOut:
            return super().structured(system=system, prompt=prompt, schema=schema, task=task)
        self.prompts.append((task, prompt))
        import re

        out = []
        for ref, body in re.findall(r'<source ref="(S\d+)"[^>]*>\n(.*?)\n</source>', prompt, re.S):
            if "Rahul Mehta" in body:
                out += [PersonOut(source_ref=ref, full_name=n, title=t, excerpt=x, left_company=d, linkedin_url=None)
                        for n, t, x, d in PEOPLE]
        return ProviderResult(True, self.key, data=PeopleOut(people=out), usage=UsageInfo(task, {}))


class FakeFinder:
    key = "hunter"

    def __init__(self, email="rahul@example.com", status=None):
        self.email, self.status, self.calls = email, status, []

    def find(self, *, full_name, domain):
        self.calls.append(full_name)
        return ProviderResult(True, self.key, data=FoundEmail(self.email, None, self.status), usage=UsageInfo("find"))


class FakeVerifier:
    key = "hunter"

    def __init__(self, raw="accept_all"):
        self.raw = raw

    def verify(self, email):
        from app.integrations.providers.email import HUNTER_VERIFY_MAP

        return ProviderResult(True, self.key, data=FoundEmail(email, self.raw, HUNTER_VERIFY_MAP[self.raw]),
                              usage=UsageInfo("verify"))


def _researched(llm=None):
    db, company, run = _company_and_run()
    run_company_research(db, run.id, ResearchDeps(llm=llm or FakePeopleLLM(), search=None,
                                                  fetcher=FakeFetcher(PEOPLE_SITE)))
    people_run = AgentRun(workspace_id=company.workspace_id, agent=AGENT, subject_type="company",
                          subject_id=company.id, status=RunStatus.queued)
    db.add(people_run)
    db.commit()
    return db, company, people_run


def test_discovery_finds_ranks_and_verifies_people():
    db, company, run = _researched()
    finder, search_hits = FakeFinder(), []

    class Search:
        key = "tavily"

        def search(self, q, max_results=6, topic="general"):
            search_hits.append(q)
            return ProviderResult(True, "tavily", data=[SearchHit(
                "https://www.linkedin.com/in/someone", "Someone - Engineer at Other Co | LinkedIn", "Engineer at Other Co")])

    run_people_discovery(db, run.id, PeopleDeps(llm=FakePeopleLLM(), search=Search(), fetcher=FakeFetcher(PEOPLE_SITE),
                                                email_finders=[finder], email_verifier=FakeVerifier()))
    db.expire_all()
    assert db.get(AgentRun, run.id).status == RunStatus.succeeded, db.get(AgentRun, run.id).error
    contacts = {c.full_name: c for c in db.scalars(select(Contact).where(Contact.is_current))}
    assert "Imaginary Person" not in contacts  # excerpt not in the source
    assert contacts["Priya Sharma"].title == "Co-founder and CEO"  # upgraded title rejected
    assert contacts["Rahul Mehta"].rank == ContactRank.primary and float(contacts["Rahul Mehta"].score) == 93
    assert contacts["Anita Rao"].rank == ContactRank.alternative
    assert contacts["Vik Das"].rank == ContactRank.rejected and "no longer works" in contacts["Vik Das"].rank_reason
    assert all(c.sources and c.sources[0]["excerpt"] for c in contacts.values())
    # only the primary contact's email is searched (credits are scarce); accept-all domain → catch_all, not verified
    assert finder.calls == ["Rahul Mehta"]
    rahul = contacts["Rahul Mehta"]
    assert rahul.email == "rahul@example.com" and rahul.email_status == EmailStatus.catch_all
    assert {v.operation for v in db.scalars(select(ContactVerification))} == {"find", "verify"}
    assert db.get(Company, company.id).status == CompanyStatus.qualified
    assert len(search_hits) == 2
    db.close()


def test_no_people_found_marks_contact_not_found():
    db, company, run = _researched()

    class Nobody(FakePeopleLLM):
        def structured(self, *, system, prompt, schema, task):
            if schema is PeopleOut:
                return ProviderResult(True, self.key, data=PeopleOut(people=[]))
            return super().structured(system=system, prompt=prompt, schema=schema, task=task)

    run_people_discovery(db, run.id, PeopleDeps(llm=Nobody(), search=None, fetcher=FakeFetcher(PEOPLE_SITE)))
    db.expire_all()
    assert db.get(Company, company.id).status == CompanyStatus.contact_not_found
    assert db.scalar(select(Contact)) is None
    db.close()


def test_suppressed_domain_is_never_searched():
    db, company, run = _researched()
    db.add(Suppression(workspace_id=company.workspace_id, domain="example.com", reason=SuppressionReason.manual))
    db.commit()
    finder = FakeFinder()
    run_people_discovery(db, run.id, PeopleDeps(llm=FakePeopleLLM(), search=None, fetcher=FakeFetcher(PEOPLE_SITE),
                                                email_finders=[finder]))
    db.expire_all()
    primary = db.scalar(select(Contact).where(Contact.rank == ContactRank.primary))
    assert primary.email_status == EmailStatus.suppressed and primary.email is None and finder.calls == []
    db.close()


def test_off_domain_address_is_not_used():
    db, company, run = _researched()
    finder = FakeFinder(email="rahul@gmail.com", status="verified")
    run_people_discovery(db, run.id, PeopleDeps(llm=FakePeopleLLM(), search=None, fetcher=FakeFetcher(PEOPLE_SITE),
                                                email_finders=[finder]))
    db.expire_all()
    primary = db.scalar(select(Contact).where(Contact.rank == ContactRank.primary))
    assert primary.email is None and primary.email_status == EmailStatus.not_found
    db.close()


def test_rerun_keeps_history_and_previous_email():
    db, company, run = _researched()
    deps = PeopleDeps(llm=FakePeopleLLM(), search=None, fetcher=FakeFetcher(PEOPLE_SITE),
                      email_finders=[FakeFinder()], email_verifier=FakeVerifier("valid"))
    run_people_discovery(db, run.id, deps)
    run2 = AgentRun(workspace_id=company.workspace_id, agent=AGENT, subject_type="company", subject_id=company.id,
                    status=RunStatus.queued)
    db.add(run2)
    db.commit()
    finder2 = FakeFinder()
    run_people_discovery(db, run2.id, PeopleDeps(llm=FakePeopleLLM(), search=None, fetcher=FakeFetcher(PEOPLE_SITE),
                                                 email_finders=[finder2]))
    db.expire_all()
    assert finder2.calls == []  # verified address carried over, no credit spent again
    current = db.scalars(select(Contact).where(Contact.is_current)).all()
    assert len(current) == 4 and db.scalar(select(Contact).where(Contact.is_current.is_(False))) is not None
    assert next(c for c in current if c.rank == ContactRank.primary).email_status == EmailStatus.verified
    db.close()


def test_people_extraction_failure_fails_run_honestly():
    db, company, run = _researched()

    class Broken(FakePeopleLLM):
        def structured(self, *, system, prompt, schema, task):
            if schema is PeopleOut:
                return ProviderResult(False, self.key, error="people_extraction: quota exceeded")
            return super().structured(system=system, prompt=prompt, schema=schema, task=task)

    run_people_discovery(db, run.id, PeopleDeps(llm=Broken(), search=None, fetcher=FakeFetcher(PEOPLE_SITE)))
    db.expire_all()
    r = db.get(AgentRun, run.id)
    assert r.status == RunStatus.failed and "quota exceeded" in r.error
    assert db.get(Company, company.id).status == CompanyStatus.qualified  # restored, not left "discovering"
    db.close()


# ---------------------------------------------------------------- API
def test_contacts_api(client, owner, monkeypatch):
    cid = _import(client)
    client.put("/api/integrations/openai", json={"values": {"api_key": "sk-test-not-real"}})
    r = client.post(f"/api/companies/{cid}/contacts/discover")
    assert r.status_code == 409 and "Research this company first" in r.json()["detail"]

    queued = []
    monkeypatch.setattr("app.jobs.enqueue_research", lambda run_id: queued.append(run_id))
    client.post(f"/api/companies/{cid}/research")
    db = get_sessionmaker()()
    run_company_research(db, queued[0], ResearchDeps(llm=FakePeopleLLM(), search=None,
                                                     fetcher=FakeFetcher(PEOPLE_SITE)))
    people_q = []
    monkeypatch.setattr("app.jobs.enqueue_people", lambda run_id: people_q.append(run_id))
    r = client.post(f"/api/companies/{cid}/contacts/discover")
    assert r.status_code == 202 and r.json()["created"]
    assert client.post(f"/api/companies/{cid}/contacts/discover").json()["created"] is False
    run_people_discovery(db, people_q[0], PeopleDeps(llm=FakePeopleLLM(), search=None,
                                                     fetcher=FakeFetcher(PEOPLE_SITE)))
    db.close()

    d = client.get(f"/api/companies/{cid}").json()
    assert d["intent_assessment"]["band"] == "medium"
    ranks = [c["rank"] for c in d["contacts"]]
    assert ranks[0] == "primary" and "rejected" in ranks
    assert d["contacts"][0]["email_status"] == "not_searched"  # no finder connected: nothing claimed

    listed = client.get("/api/contacts?rank=primary").json()
    assert listed["total"] == 1 and listed["items"][0]["company"]["domain"] == "example.com"

    anita = next(c for c in d["contacts"] if c["full_name"] == "Anita Rao")
    r = client.post(f"/api/contacts/{anita['id']}/find-email")
    assert r.status_code == 409 and "No email finder" in r.json()["detail"]

    r = client.post(f"/api/contacts/{anita['id']}/make-primary", json={"reason": "Owns the SOC 2 programme"})
    assert r.status_code == 200 and r.json()["rank"] == "primary" and r.json()["selected_by_human"]
    d = client.get(f"/api/companies/{cid}").json()
    assert sum(c["rank"] == "primary" for c in d["contacts"]) == 1

    vik = next(c for c in d["contacts"] if c["full_name"] == "Vik Das")
    r = client.post(f"/api/contacts/{vik['id']}/make-primary", json={"reason": "try"})
    assert r.status_code == 409
    audit = client.get("/api/audit").json()
    assert any(a["action"] == "contact.made_primary" for a in audit["items"])
