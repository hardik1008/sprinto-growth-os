import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ActorType, AgentRun, AgentRunEvent, AuditLog, RunStatus


@dataclass
class RequestContext:
    ip: str | None = None
    user_agent: str | None = None


def record_audit(
    db: Session,
    *,
    workspace_id: uuid.UUID | None,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.user,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    before: dict | None = None,
    after: dict | None = None,
    ctx: RequestContext | None = None,
) -> AuditLog:
    """Append an audit entry in the caller's transaction (committed together with the change)."""
    entry = AuditLog(
        workspace_id=workspace_id,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        ip=ctx.ip if ctx else None,
        user_agent=(ctx.user_agent or "")[:400] if ctx else None,
    )
    db.add(entry)
    return entry


class RunRecorder:
    """Records an agent run and its timeline events (powers the inspectable timeline)."""

    def __init__(self, db: Session, run: AgentRun):
        self.db = db
        self.run = run
        self._seq = 0

    @classmethod
    def start(
        cls,
        db: Session,
        *,
        workspace_id: uuid.UUID,
        agent: str,
        subject_type: str | None = None,
        subject_id: uuid.UUID | None = None,
        input: dict | None = None,
        triggered_by: uuid.UUID | None = None,
    ) -> "RunRecorder":
        run = AgentRun(
            workspace_id=workspace_id,
            agent=agent,
            subject_type=subject_type,
            subject_id=subject_id,
            status=RunStatus.running,
            started_at=datetime.now(UTC),
            input=input or {},
            triggered_by=triggered_by,
        )
        db.add(run)
        db.flush()
        rec = cls(db, run)
        rec.event("started", f"{agent.replace('_', ' ').capitalize()} started")
        return rec

    @classmethod
    def resume(cls, db: Session, run: AgentRun) -> "RunRecorder":
        """Continue recording on an existing run (e.g. a queued run picked up by a worker)."""
        rec = cls(db, run)
        rec._seq = db.scalar(select(func.max(AgentRunEvent.seq)).where(AgentRunEvent.run_id == run.id)) or 0
        return rec

    def event(self, type_: str, message: str, payload: dict | None = None) -> None:
        self._seq += 1
        self.db.add(AgentRunEvent(run_id=self.run.id, seq=self._seq, type=type_, message=message, payload=payload or {}))

    def succeed(self, output: dict | None = None, message: str = "Completed") -> None:
        self.run.status = RunStatus.succeeded
        self.run.output = output or {}
        self.run.finished_at = datetime.now(UTC)
        self.event("completed", message, output)

    def fail(self, error: str) -> None:
        self.run.status = RunStatus.failed
        self.run.error = error
        self.run.finished_at = datetime.now(UTC)
        self.event("error", error)
