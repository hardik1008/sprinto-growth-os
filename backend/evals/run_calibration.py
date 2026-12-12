"""Run the real research pipeline on the calibration set and compare decisions with the hypotheses.

Usage (from backend/):
  EVAL_DATABASE_URL=postgresql+psycopg://.../sgos_eval \
  EVAL_LLM_PROVIDER=openai EVAL_LLM_API_KEY=... [EVAL_LLM_MODEL=gpt-5.4-mini] [EVAL_LLM_BASE_URL=...] \
  EVAL_TAVILY_API_KEY=... python -m evals.run_calibration [--limit N]

Safety: refuses any database whose name does not contain "eval". Costs real API credits.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

db_url = os.environ.get("EVAL_DATABASE_URL", "")
if "eval" not in db_url.rsplit("/", 1)[-1]:
    sys.exit("EVAL_DATABASE_URL must point to a dedicated database whose name contains 'eval'.")
os.environ["DATABASE_URL"] = db_url

from alembic.config import Config
from sqlalchemy import select

from alembic import command
from app.db.session import get_sessionmaker
from app.integrations.providers.llm import LLM_ADAPTERS
from app.integrations.providers.search import TavilySearch
from app.models import (
    AgentRun,
    Company,
    Contact,
    IcpAssessment,
    IntentAssessment,
    RunStatus,
    Workspace,
)
from app.services.domains import normalize_website
from app.services.people.discovery import AGENT as PEOPLE_AGENT
from app.services.people.discovery import PeopleDeps, run_people_discovery
from app.services.research.fetcher import Fetcher
from app.services.research.pipeline import AGENT, ResearchDeps, run_company_research


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--only", default="", help="comma-separated domains to run (default: all)")
    ap.add_argument("--people", action="store_true", help="also run decision-maker discovery after qualification")
    ap.add_argument("--draft", action="store_true", help="also draft and judge a first email for the primary contact")
    ap.add_argument("--repeat", type=int, default=1, help="run each company this many times (stability check)")
    args = ap.parse_args()
    here = Path(__file__).parent
    cfg = Config(str(here.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(here.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    provider = os.environ.get("EVAL_LLM_PROVIDER", "openai")
    llm = LLM_ADAPTERS[provider]({k: v for k, v in {
        "api_key": os.environ["EVAL_LLM_API_KEY"], "model": os.environ.get("EVAL_LLM_MODEL", ""),
        "base_url": os.environ.get("EVAL_LLM_BASE_URL", "")}.items() if v})
    global _LLM
    _LLM = llm
    search = TavilySearch({"api_key": os.environ["EVAL_TAVILY_API_KEY"]}) if os.environ.get("EVAL_TAVILY_API_KEY") else None

    data = json.loads((here / "icp_calibration.json").read_text())
    db = get_sessionmaker()()
    rows = []
    only = {d.strip() for d in args.only.split(",") if d.strip()}
    items = [i for i in data["companies"] if not only or normalize_website(i["website"]).domain in only]
    for item in [i for i in items[: args.limit] for _ in range(args.repeat)]:
        nd = normalize_website(item["website"])
        ws = Workspace(name="ICP calibration", settings={"outreach": {
            "sender_name": "Eval Run", "sender_title": "Growth", "opt_out_line": "Reply 'no thanks' and I won't write again."}})  # one per run, so --repeat can add the same domain again
        db.add(ws)
        db.flush()
        company = Company(workspace_id=ws.id, domain=nd.domain, website_url=item["website"])
        db.add(company)
        db.flush()
        run = AgentRun(workspace_id=ws.id, agent=AGENT, subject_type="company", subject_id=company.id,
                       status=RunStatus.queued)
        db.add(run)
        db.commit()
        with Fetcher() as fetcher:
            run_company_research(db, run.id, ResearchDeps(llm=llm, search=search, fetcher=fetcher))
        a = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id))
        db.refresh(run)
        decision = a.decision.value if a else f"run {run.status.value}: {run.error}"
        ok = a is not None and decision in item["expected"]
        rows.append((nd.domain, decision, float(a.total_score) if a else None, float(a.coverage) if a else None,
                     "/".join(item["expected"]), ok))
        print(f"{'✓' if ok else '✗'} {nd.domain:22} {decision:24} score={rows[-1][2]} coverage={rows[-1][3]} "
              f"expected={rows[-1][4]} gates={[g['key'] for g in (a.gates if a else []) if g['triggered']]} "
              f"samples={[s['score'] for s in (a.samples if a else [])]} flags={a.flags if a else []}", flush=True)
        intent = db.scalar(select(IntentAssessment).where(IntentAssessment.company_id == company.id))
        if intent:
            print(f"    intent {intent.band} {float(intent.total_score)} coverage={float(intent.coverage)} "
                  f"top={intent.top_trigger}", flush=True)
        if args.people and a is not None:
            prun = AgentRun(workspace_id=ws.id, agent=PEOPLE_AGENT, subject_type="company", subject_id=company.id,
                            status=RunStatus.queued)
            db.add(prun)
            db.commit()
            with Fetcher() as fetcher:
                run_people_discovery(db, prun.id, PeopleDeps(llm=llm, search=search, fetcher=fetcher))
            db.refresh(prun)
            print(f"    people run {prun.status.value}: {prun.error or ''}", flush=True)
            for c in db.scalars(select(Contact).where(Contact.company_id == company.id, Contact.is_current)
                                .order_by(Contact.score.desc())):
                print(f"    {c.rank.value:11} {float(c.score):5.0f} {c.full_name} — {c.title} "
                      f"[{', '.join(s['category'] for s in c.sources)}]", flush=True)
            if args.draft:
                _draft(db, ws, company)
    agree = sum(r[5] for r in rows)
    print(f"\nAgreement with hypotheses: {agree}/{len(rows)}")


def _draft(db, ws, company) -> None:
    """Eval-only: the one Sprinto statement is the case brief's own description of the product."""
    from app.models import (
        ClaimKind,
        ContactRank,
        DraftKind,
        DraftStatus,
        DraftVersion,
        EmailDraft,
        ProductClaim,
    )
    from app.services.drafting.agent import AGENT as DRAFT_AGENT
    from app.services.drafting.agent import DraftingBlocked, build_brief, run_drafting

    db.add(ProductClaim(workspace_id=ws.id, kind=ClaimKind.positioning, title="What Sprinto does (case brief)",
                        statement="Sprinto sells software that automates compliance certification (SOC 2, ISO 27001 "
                                  "and GDPR) to SaaS companies."))
    contact = db.scalar(select(Contact).where(Contact.company_id == company.id, Contact.is_current,
                                              Contact.rank == ContactRank.primary))
    if contact is None:
        print("    draft: no primary contact", flush=True)
        return
    try:
        brief = build_brief(db, company, contact)
    except DraftingBlocked as exc:
        print(f"    draft blocked: {exc}", flush=True)
        return
    d = EmailDraft(workspace_id=ws.id, company_id=company.id, contact_id=contact.id, kind=DraftKind.first_touch,
                   status=DraftStatus.generating, brief=brief)
    db.add(d)
    db.flush()
    run = AgentRun(workspace_id=ws.id, agent=DRAFT_AGENT, subject_type="company", subject_id=company.id,
                   status=RunStatus.queued, input={"draft_id": str(d.id)})
    db.add(run)
    db.commit()
    run_drafting(db, run.id, _LLM)
    db.refresh(d)
    for v in db.scalars(select(DraftVersion).where(DraftVersion.draft_id == d.id).order_by(DraftVersion.version_no)):
        print(f"    draft v{v.version_no} quality={v.quality_score} hard={[f['code'] for f in v.hard_failures]}", flush=True)
        print("      " + "; ".join(f"{r['key']} {r['score']}/{r['max']}" for r in v.quality_breakdown), flush=True)
    if d.current_version_id:
        v = db.get(DraftVersion, d.current_version_id)
        print(f"    SUBJECT: {v.subject}\n" + "\n".join("    | " + ln for ln in v.body_text.splitlines()), flush=True)
    else:
        print(f"    draft failed: {d.error}", flush=True)


_LLM = None


if __name__ == "__main__":
    main()
