"""Learning rules (Agent 16). Rules are proposed from repeated reviewer edits and used in drafting only after a
person activates them; until then this returns nothing."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session


def active_rule_texts(db: Session, workspace_id: uuid.UUID) -> list[str]:
    return []
