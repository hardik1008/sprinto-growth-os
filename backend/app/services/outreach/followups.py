"""Agent 13, follow-ups. Due follow-ups become drafts in Review Studio; nothing is sent without approval.

A follow-up is drafted only while the thread is still active (no reply of any kind other than an automatic one),
the address is not suppressed, and the previous step has been sent or cancelled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentRun,
    Contact,
    DraftKind,
    DraftStatus,
    EmailDraft,
    EmailMessage,
    EmailThread,
    FollowUpStatus,
    FollowUpTask,
    MessageDirection,
    MessageStatus,
    RunStatus,
    ThreadStatus,
    Workspace,
)
from app.services.audit import RunRecorder
from app.services.drafting.agent import AGENT, DraftingBlocked, generate, strip_footer
from app.services.outreach.common import cancel_follow_ups, is_suppressed

KINDS = {1: DraftKind.follow_up_1, 2: DraftKind.follow_up_2}


@dataclass
class TickStats:
    drafted: int = 0
    cancelled: int = 0
    waiting: int = 0
    errors: list[str] = field(default_factory=list)


def _first_draft(db: Session, thread: EmailThread) -> EmailDraft | None:
    return db.scalar(select(EmailDraft).where(EmailDraft.thread_id == thread.id,
                                              EmailDraft.kind == DraftKind.first_touch))


def tick(db: Session, workspace_id, llm, rules: list[str] | None = None, now: datetime | None = None) -> TickStats:
    now = now or datetime.now(UTC)
    stats = TickStats()
    ws = db.get(Workspace, workspace_id)
    due = list(db.scalars(select(FollowUpTask).where(
        FollowUpTask.workspace_id == workspace_id, FollowUpTask.status == FollowUpStatus.scheduled,
        FollowUpTask.due_at <= now).order_by(FollowUpTask.due_at).with_for_update(skip_locked=True)))
    for task in due:
        thread = db.get(EmailThread, task.thread_id)
        contact = db.get(Contact, thread.contact_id) if thread.contact_id else None
        reason = None
        if thread.status != ThreadStatus.active:
            reason = f"Thread is {thread.status.value.replace('_', ' ')}"
        elif contact is None or not contact.email:
            reason = "Contact no longer has an address"
        elif is_suppressed(db, workspace_id, contact.email):
            reason = "Address is suppressed"
        if reason:
            stats.cancelled += cancel_follow_ups(db, thread.id, reason)
            continue
        if task.step > 1:
            prev = db.scalar(select(FollowUpTask).where(FollowUpTask.thread_id == thread.id,
                                                        FollowUpTask.step == task.step - 1))
            if prev and prev.status in (FollowUpStatus.scheduled, FollowUpStatus.drafted):
                stats.waiting += 1  # the earlier follow-up is still waiting for approval
                continue
        if llm is None:
            task.error = "No language model connected"
            stats.errors.append(task.error)
            continue
        first = _first_draft(db, thread)
        if first is None or not first.brief:
            stats.cancelled += cancel_follow_ups(db, thread.id, "No original brief to build on")
            continue
        sent = list(db.scalars(select(EmailMessage).where(
            EmailMessage.thread_id == thread.id, EmailMessage.direction == MessageDirection.outbound,
            EmailMessage.status == MessageStatus.sent).order_by(EmailMessage.occurred_at)))
        brief = {**first.brief, "subject": thread.subject if thread.subject.lower().startswith("re:")
                 else f"Re: {thread.subject}",
                 "previous": [{"subject": m.subject, "body": strip_footer(m.body_text, ws)} for m in sent],
                 "step": task.step,
                 "final": not db.scalar(select(FollowUpTask.id).where(FollowUpTask.thread_id == thread.id,
                                                                      FollowUpTask.step > task.step))}
        draft = EmailDraft(workspace_id=workspace_id, company_id=thread.company_id, contact_id=contact.id,
                           campaign_id=thread.campaign_id, thread_id=thread.id, kind=KINDS.get(task.step,
                                                                                              DraftKind.follow_up_2),
                           status=DraftStatus.generating, brief=brief)
        db.add(draft)
        db.flush()
        run = AgentRun(workspace_id=workspace_id, agent=AGENT, subject_type="company", subject_id=thread.company_id,
                       status=RunStatus.running, started_at=now,
                       input={"draft_id": str(draft.id), "follow_up_step": task.step})
        db.add(run)
        db.flush()
        draft.run_id = run.id
        task.draft_id, task.status, task.error = draft.id, FollowUpStatus.drafted, None
        rec = RunRecorder(db, run)
        rec.event("step", f"Follow-up {task.step} due: drafting for approval")
        db.commit()
        try:
            v = generate(db, draft, llm, run=run, rec=rec, rules=rules)
            draft.status = DraftStatus.needs_review
            rec.succeed({"version": v.version_no}, message=f"Follow-up {task.step} ready for review: "
                                                           f"quality {v.quality_score} / 100")
            stats.drafted += 1
        except DraftingBlocked as exc:
            db.rollback()
            draft, task = db.get(EmailDraft, draft.id), db.get(FollowUpTask, task.id)
            draft.status, draft.error = DraftStatus.failed, str(exc)
            # Leave it scheduled and try again in an hour; the failure is shown on the task.
            task.status, task.error, task.draft_id = FollowUpStatus.scheduled, str(exc), None
            task.due_at = now + timedelta(hours=1)
            RunRecorder.resume(db, db.get(AgentRun, run.id)).fail(str(exc))
            stats.errors.append(str(exc))
        db.commit()
    db.commit()
    return stats
