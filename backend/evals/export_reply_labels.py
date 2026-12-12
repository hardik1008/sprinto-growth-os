"""Export replies whose label a person set or corrected in Conversations, as input for run_reply_eval.

Read-only against the application database (DATABASE_URL). The file contains real reply text from your mailbox:
keep it private and delete it after the evaluation.

  python -m evals.export_reply_labels --workspace <workspace id> --out replies.jsonl
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models import EmailMessage, ReplyClassification


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True, type=uuid.UUID)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    db = get_sessionmaker()()
    db.execute(__import__("sqlalchemy").text("SET TRANSACTION READ ONLY"))
    rows = db.execute(select(EmailMessage, ReplyClassification)
                      .join(ReplyClassification, ReplyClassification.message_id == EmailMessage.id)
                      .where(EmailMessage.workspace_id == args.workspace, ReplyClassification.classifier == "human")
                      .order_by(ReplyClassification.created_at)).all()
    latest = {}
    for m, c in rows:
        latest[m.id] = {"subject": m.subject, "body": m.body_text, "from_email": m.from_email, "headers": m.headers,
                        "label": c.label.value}
    args.out.write_text("".join(json.dumps(r) + "\n" for r in latest.values()))
    print(f"Wrote {len(latest)} labelled replies to {args.out}")
    db.rollback()


if __name__ == "__main__":
    main()
