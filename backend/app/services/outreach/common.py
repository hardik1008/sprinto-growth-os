"""Shared outreach helpers: suppression, working-day scheduling, follow-up cancellation."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    DraftStatus,
    EmailDraft,
    FollowUpStatus,
    FollowUpTask,
    Suppression,
    SuppressionReason,
    Workspace,
)

SEND_HOUR = time(10, 30)  # follow-ups become due at 10:30 local time on a working day


def hashed_address(email: str) -> str:
    """How an erased person's address is kept on the suppression list: enough to recognise it, not to read it."""
    return "sha256:" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def address_keys(email: str) -> list[str]:
    e = email.strip().lower()
    return [e, hashed_address(e)]


def is_suppressed(db: Session, workspace_id, email: str | None) -> bool:
    if not email or "@" not in email:
        return False
    email = email.strip().lower()
    return db.scalar(select(Suppression.id).where(
        Suppression.workspace_id == workspace_id,
        or_(Suppression.email.in_(address_keys(email)), Suppression.domain == email.rsplit("@", 1)[1])).limit(1)) \
        is not None


def suppress(db: Session, workspace_id, email: str, reason: SuppressionReason, note: str) -> bool:
    """Adds the address to the suppression list. Returns False if it was already there."""
    email = email.strip().lower()
    if db.scalar(select(Suppression.id).where(Suppression.workspace_id == workspace_id,
                                              Suppression.email.in_(address_keys(email)))):
        return False
    db.add(Suppression(workspace_id=workspace_id, email=email, reason=reason, note=note[:500]))
    db.flush()
    return True


def tz(ws: Workspace) -> ZoneInfo:
    try:
        return ZoneInfo(ws.timezone or "Asia/Kolkata")
    except (KeyError, ValueError):
        return ZoneInfo("Asia/Kolkata")


def working_day_at(ws: Workspace, after: datetime, days: int) -> datetime:
    """`days` calendar days after `after`, moved to the next Mon–Fri, at 10:30 in the workspace's time zone."""
    local = (after.astimezone(tz(ws)) + timedelta(days=days)).date()
    while local.weekday() >= 5:
        local += timedelta(days=1)
    return datetime.combine(local, SEND_HOUR, tzinfo=tz(ws)).astimezone(UTC)


def start_of_today(ws: Workspace, now: datetime | None = None) -> datetime:
    local = (now or datetime.now(UTC)).astimezone(tz(ws))
    return datetime.combine(local.date(), time(0), tzinfo=tz(ws)).astimezone(UTC)


def cancel_follow_ups(db: Session, thread_id, reason: str) -> int:
    """Stops every pending follow-up in a thread, including drafts still waiting for approval."""
    n = 0
    for t in db.scalars(select(FollowUpTask).where(
            FollowUpTask.thread_id == thread_id,
            FollowUpTask.status.in_((FollowUpStatus.scheduled, FollowUpStatus.drafted))).with_for_update()):
        t.status, t.cancel_reason = FollowUpStatus.cancelled, reason[:500]
        if t.draft_id:
            d = db.get(EmailDraft, t.draft_id)
            if d and d.status in (DraftStatus.generating, DraftStatus.needs_review, DraftStatus.approved,
                                  DraftStatus.failed):
                d.status, d.rejected_reason = DraftStatus.rejected, f"Follow-up cancelled: {reason}"[:500]
        n += 1
    return n
