"""Measure the reply classifier (Agent 12) against replies a person has labelled.

No examples ship with this harness. Its input is a JSONL file of *real* replies with the label a person gave them,
one object per line:

  {"subject": "Re: ...", "body": "the reply text", "label": "interested",
   "from_email": "optional", "headers": {"optional": "allow-listed headers"}}

Labels: interested, meeting_request, question, not_now, not_interested, opt_out, referral, out_of_office,
auto_reply, bounce, unclear.

The easiest source is your own workspace: every time someone corrects a label in Conversations, that correction is
ground truth. `python -m evals.export_reply_labels --workspace <id> --out replies.jsonl` exports them (read-only).

Usage (from backend/):
  EVAL_DATABASE_URL=postgresql+psycopg://.../sgos_eval \
  EVAL_LLM_PROVIDER=openai EVAL_LLM_API_KEY=... [EVAL_LLM_MODEL=...] [EVAL_LLM_BASE_URL=...] \
  python -m evals.run_reply_eval replies.jsonl [--rules-only]

Reports accuracy, how often the classifier sent a reply to a person (needs_review), and a confusion table. The two
errors that matter most are listed separately: a real opt-out that was missed, and anything labelled opt-out that was
not one. Costs real API credits unless --rules-only. Refuses any database whose name does not contain "eval".
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

db_url = os.environ.get("EVAL_DATABASE_URL", "")
if "eval" not in db_url.rsplit("/", 1)[-1]:
    sys.exit("EVAL_DATABASE_URL must point to a dedicated database whose name contains 'eval'.")
os.environ["DATABASE_URL"] = db_url

from alembic.config import Config  # noqa: E402

from alembic import command  # noqa: E402
from app.db.session import get_sessionmaker  # noqa: E402
from app.integrations.providers.llm import LLM_ADAPTERS  # noqa: E402
from app.models import (  # noqa: E402
    EmailMessage,
    MessageDirection,
    MessageStatus,
    ReplyLabel,
    Workspace,
)
from app.services.outreach.replies import llm_classify, new_text, rule_classify  # noqa: E402

LABELS = [x.value for x in ReplyLabel]


def load(path: Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("label") not in LABELS or not isinstance(r.get("body"), str):
            sys.exit(f"line {n}: needs a 'body' string and a 'label' in {LABELS}")
        rows.append(r)
    if not rows:
        sys.exit("No labelled replies in the file.")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--rules-only", action="store_true", help="only the deterministic rules (no model, no cost)")
    args = ap.parse_args()
    rows = load(args.path)

    here = Path(__file__).parent
    cfg = Config(str(here.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(here.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    llm = None
    if not args.rules_only:
        llm = LLM_ADAPTERS[os.environ.get("EVAL_LLM_PROVIDER", "openai")]({k: v for k, v in {
            "api_key": os.environ["EVAL_LLM_API_KEY"], "model": os.environ.get("EVAL_LLM_MODEL", ""),
            "base_url": os.environ.get("EVAL_LLM_BASE_URL", "")}.items() if v})

    db = get_sessionmaker()()
    ws = Workspace(name="Reply eval")
    db.add(ws)
    db.flush()
    confusion: Counter = Counter()
    review = by_rule = 0
    out = []
    for r in rows:
        msg = EmailMessage(workspace_id=ws.id, direction=MessageDirection.inbound, status=MessageStatus.received,
                           from_email=r.get("from_email") or "someone@reply.invalid", to_email="me@sender.invalid",
                           subject=r.get("subject") or "", body_text=r["body"], headers=r.get("headers") or {})
        text = new_text(msg.body_text)
        d = rule_classify(msg, text)
        if d is not None:
            by_rule += 1
        elif llm is not None:
            d = llm_classify(llm, msg, text, db, ws.id)
        if d is None:
            got, needs_review = "unclear", True
        else:
            got, needs_review = d.label.value, d.needs_review
        review += needs_review
        confusion[(r["label"], got)] += 1
        out.append({"expected": r["label"], "got": got, "needs_review": needs_review,
                    "classifier": d.classifier if d else "none", "body": r["body"][:120]})
    db.rollback()

    n = len(rows)
    correct = sum(v for (e, g), v in confusion.items() if e == g)
    missed_opt_out = [o for o in out if o["expected"] == "opt_out" and o["got"] != "opt_out"]
    false_opt_out = [o for o in out if o["got"] == "opt_out" and o["expected"] != "opt_out"]
    print(f"Replies: {n}   decided by rules: {by_rule}   accuracy: {correct / n:.1%}   sent to a person: {review}")
    print(f"Missed opt-outs: {len(missed_opt_out)}   wrong opt-outs: {len(false_opt_out)}")
    print("\nexpected → got")
    for (e, g), v in sorted(confusion.items()):
        print(f"  {e:16} {'✓' if e == g else '→ ' + g:18} {v}")
    for o in missed_opt_out + false_opt_out:
        print(f"\n[{o['expected']} → {o['got']}] {o['body']}")
    (here / "reply_eval_last.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
