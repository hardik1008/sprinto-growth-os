"""Milestone 3 stability: median of independent scoring samples, near-threshold flag, homepage retry.
Fixtures are test-only (example.com) and never touch the application database."""

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import AgentRun, IcpAssessment, RunStatus
from app.services.research.pipeline import ResearchDeps, run_company_research
from app.services.scoring.icp import ScoringResult, combine_samples
from tests.test_research import SITE, FakeFetcher, FakeLLM, _company_and_run


def _r(total, decision, coverage="1.0", gates=None):
    return ScoringResult(total=Decimal(str(total)), known_max=100, coverage=Decimal(coverage), criteria=[],
                         gates=gates or [], decision=decision)


def _gate(c, key):
    return next(g for g in c.result.gates if g["key"] == key)


def test_unanimous_samples_keep_decision_and_take_median():
    c = combine_samples([_r(84, "qualified"), _r(91, "qualified"), _r(86, "qualified")])
    assert c.result.total == Decimal(86) and c.result.decision == "qualified"
    assert not _gate(c, "split_decision")["triggered"] and c.flags == []
    assert [s["score"] for s in c.samples] == [84.0, 91.0, 86.0]


def test_split_samples_go_to_human_review():
    # Rocketlane-like: the same evidence scored 69.5, 59.5 and 62.0
    c = combine_samples([_r(69.5, "needs_review"), _r(59.5, "not_qualified"), _r(62.0, "not_qualified")])
    assert c.result.total == Decimal("62.0")
    assert c.result.decision == "needs_review"
    assert _gate(c, "split_decision")["triggered"]
    assert "split_decision" in c.flags and "near_threshold" in c.flags


def test_even_count_takes_the_lower_middle():
    c = combine_samples([_r(70, "needs_review"), _r(90, "qualified")])
    assert c.result.total == Decimal(70) and c.result.decision == "needs_review"


@pytest.mark.parametrize("total,flag", [(81, True), (77, True), (66, True), (61, True), (72, False), (95, False),
                                        (40, False)])
def test_near_threshold_flag(total, flag):
    decision = "qualified" if total >= 80 else "needs_review" if total >= 65 else "not_qualified"
    c = combine_samples([_r(total, decision)])
    assert ("near_threshold" in c.flags) is flag
    assert c.result.decision == decision  # a flag never changes the decision


def test_no_near_threshold_flag_when_a_gate_or_coverage_decided():
    reject = [{"key": "competitor", "kind": "reject", "triggered": True, "detail": "", "evidence_ids": []}]
    assert combine_samples([_r(79, "not_qualified", gates=reject)]).flags == []
    assert combine_samples([_r(64, "insufficient_evidence", coverage="0.5")]).flags == []


def test_single_sample_has_no_split_gate():
    c = combine_samples([_r(90, "qualified")])
    assert not any(g["key"] == "split_decision" for g in c.result.gates)


def test_failed_samples_are_recorded():
    c = combine_samples([_r(90, "qualified"), _r(88, "qualified")], failed=1)
    assert "partial_samples" in c.flags and len(c.samples) == 3 and c.samples[-1]["error"]


# ---------------------------------------------------------------- pipeline
def test_pipeline_scores_three_samples():
    db, company, run = _company_and_run()
    llm = FakeLLM()
    run_company_research(db, run.id, ResearchDeps(llm=llm, search=None, fetcher=FakeFetcher(SITE)))
    db.expire_all()
    a = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id))
    assert sum(1 for t, _ in llm.prompts if t == "icp_scoring") == get_settings().icp_scoring_samples == 3
    assert len(a.samples) == 3 and a.flags == [] and a.decision.value == "qualified"
    db.close()


def test_one_failed_sample_still_scores_two_fail_the_run():
    db, company, run = _company_and_run()
    run_company_research(db, run.id, ResearchDeps(llm=FakeLLM(failing_scoring_calls=1), search=None,
                                                  fetcher=FakeFetcher(SITE)))
    db.expire_all()
    assert db.get(AgentRun, run.id).status == RunStatus.succeeded
    a = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id))
    assert "partial_samples" in a.flags
    db.close()

    db, company, run = _company_and_run()
    run_company_research(db, run.id, ResearchDeps(llm=FakeLLM(failing_scoring_calls=2), search=None,
                                                  fetcher=FakeFetcher(SITE)))
    db.expire_all()
    r = db.get(AgentRun, run.id)
    assert r.status == RunStatus.failed and "ICP scoring failed" in r.error
    db.close()


class FlakyFetcher(FakeFetcher):
    """Times out on every request until `timeouts` requests have been made."""

    def __init__(self, pages, timeouts, error="Timed out"):
        super().__init__(pages)
        self.timeouts = timeouts
        self.error = error

    def fetch(self, url):
        from app.services.research.fetcher import FetchResult

        if self.timeouts > 0:
            self.timeouts -= 1
            self.calls.append(url)
            return FetchResult(url, None, None, None, None, False, self.error, 15000)
        return super().fetch(url)


@pytest.fixture
def no_retry_delay(monkeypatch):
    monkeypatch.setattr(get_settings(), "research_retry_delay", 0)


def test_homepage_is_retried_once_after_a_timeout(no_retry_delay):
    db, company, run = _company_and_run()
    fetcher = FlakyFetcher(SITE, timeouts=3)  # all three homepage spellings time out
    run_company_research(db, run.id, ResearchDeps(llm=FakeLLM(), search=None, fetcher=fetcher))
    db.expire_all()
    a = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id))
    assert a.decision.value == "qualified"
    assert not any(g["key"] == "unreachable" and g["triggered"] for g in a.gates)
    db.close()


def test_http_refusal_is_not_retried(no_retry_delay):
    db, company, run = _company_and_run()
    fetcher = FlakyFetcher(SITE, timeouts=3, error="HTTP 403")
    run_company_research(db, run.id, ResearchDeps(llm=FakeLLM(), search=None, fetcher=fetcher))
    assert len([u for u in fetcher.calls if u.rstrip("/").endswith("example.com")]) == 3  # no 4th attempt
    db.close()
