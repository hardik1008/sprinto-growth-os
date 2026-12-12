"""ORM models. Milestone 1 tables only; later milestones add their tables via new migrations
(see docs/06-database-schema.md)."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


# ---------------------------------------------------------------- enums
class Role(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    growth_lead = "growth_lead"
    reviewer = "reviewer"
    viewer = "viewer"


class CampaignStatus(str, enum.Enum):
    draft = "draft"
    active = "active"
    paused = "paused"
    completed = "completed"
    archived = "archived"


class CampaignSource(str, enum.Enum):
    manual = "manual"
    csv = "csv"
    xlsx = "xlsx"


class CompanyStatus(str, enum.Enum):
    """Pipeline states (docs/04-agent-workflow.md). M1 only ever sets `pending`."""

    pending = "pending"
    researching = "researching"
    research_failed = "research_failed"
    qualifying = "qualifying"
    qualified = "qualified"
    needs_review = "needs_review"
    disqualified = "disqualified"
    insufficient_evidence = "insufficient_evidence"
    discovering_contacts = "discovering_contacts"
    contact_not_found = "contact_not_found"
    drafting = "drafting"
    awaiting_review = "awaiting_review"
    approved = "approved"
    sent = "sent"
    replied = "replied"
    meeting_booked = "meeting_booked"
    closed = "closed"
    opted_out = "opted_out"


class IntegrationStatus(str, enum.Enum):
    not_configured = "not_configured"
    configured = "configured"  # credentials saved, not yet tested
    connected = "connected"  # last health check succeeded
    error = "error"  # last health check failed
    disabled = "disabled"


class ActorType(str, enum.Enum):
    user = "user"
    agent = "agent"
    system = "system"


class RunStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"
    awaiting_human = "awaiting_human"


class SuppressionReason(str, enum.Enum):
    unsubscribe = "unsubscribe"
    bounce = "bounce"
    manual = "manual"
    complaint = "complaint"


# ---------------------------------------------------------------- identity
class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("uq_users_email_lower", func.lower(email), unique=True),)


class Workspace(IdMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="Asia/Kolkata")
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class WorkspaceMember(IdMixin, TimestampMixin, Base):
    __tablename__ = "workspace_members"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[Role] = mapped_column(_enum(Role, "member_role"), nullable=False)

    user: Mapped[User] = relationship()
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)


# ---------------------------------------------------------------- campaigns & companies
class Campaign(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[CampaignStatus] = mapped_column(
        _enum(CampaignStatus, "campaign_status"), nullable=False, server_default=CampaignStatus.draft.value
    )
    source: Mapped[CampaignSource] = mapped_column(_enum(CampaignSource, "campaign_source"), nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(255))
    intake_report: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (Index("ix_campaigns_workspace_created", "workspace_id", "created_at"),)


class Company(IdMixin, TimestampMixin, Base):
    __tablename__ = "companies"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    website_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))  # set only from research evidence
    status: Mapped[CompanyStatus] = mapped_column(
        _enum(CompanyStatus, "company_status"), nullable=False, server_default=CompanyStatus.pending.value
    )
    first_seen_campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("campaigns.id", ondelete="SET NULL")
    )

    __table_args__ = (UniqueConstraint("workspace_id", "domain"),)


class CampaignCompany(IdMixin, Base):
    __tablename__ = "campaign_companies"
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    raw_input: Mapped[str] = mapped_column(Text, nullable=False)
    source_row: Mapped[int | None] = mapped_column(Integer)
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    company: Mapped[Company] = relationship()
    __table_args__ = (UniqueConstraint("campaign_id", "company_id"),)


# ---------------------------------------------------------------- platform
class Integration(IdMixin, TimestampMixin, Base):
    __tablename__ = "integrations"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    capability: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[IntegrationStatus] = mapped_column(
        _enum(IntegrationStatus, "integration_status"), nullable=False
    )
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    secrets_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    secret_hints: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("workspace_id", "provider"),)


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_logs"
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    actor_type: Mapped[ActorType] = mapped_column(_enum(ActorType, "actor_type"), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    actor: Mapped[User | None] = relationship()
    __table_args__ = (
        Index("ix_audit_logs_workspace_created", "workspace_id", "created_at"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
    )


class AgentRun(IdMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    agent: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_type: Mapped[str | None] = mapped_column(String(64))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[RunStatus] = mapped_column(_enum(RunStatus, "run_status"), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    input: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    output: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    events: Mapped[list["AgentRunEvent"]] = relationship(order_by="AgentRunEvent.seq", cascade="all, delete-orphan")
    __table_args__ = (
        Index("ix_agent_runs_workspace_created", "workspace_id", "created_at"),
        Index("ix_agent_runs_subject", "subject_type", "subject_id"),
    )


class AgentRunEvent(IdMixin, Base):
    __tablename__ = "agent_run_events"
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("run_id", "seq"),)


class UsageRecord(IdMixin, Base):
    __tablename__ = "usage_records"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    units: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    cost_is_estimate: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(BigInteger)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (Index("ix_usage_workspace_provider_created", "workspace_id", "provider", "created_at"),)


class Suppression(IdMixin, Base):
    __tablename__ = "suppression_list"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    email: Mapped[str | None] = mapped_column(String(320))
    domain: Mapped[str | None] = mapped_column(String(253))
    reason: Mapped[SuppressionReason] = mapped_column(_enum(SuppressionReason, "suppression_reason"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("uq_suppression_ws_email", "workspace_id", "email", unique=True, postgresql_where=text("email IS NOT NULL")),
        Index(
            "uq_suppression_ws_domain", "workspace_id", "domain", unique=True, postgresql_where=text("domain IS NOT NULL")
        ),
        CheckConstraint("(email IS NULL) <> (domain IS NULL)", name="one_target"),
        Index("ix_suppression_ws", "workspace_id"),
    )
