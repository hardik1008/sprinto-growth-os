"""ORM models. Milestone 1–2 tables; later milestones add their tables via new migrations
(see docs/06-database-schema.md)."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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


# ---------------------------------------------------------------- research & qualification (Milestone 2)
class IcpDecision(str, enum.Enum):
    qualified = "qualified"
    needs_review = "needs_review"
    not_qualified = "not_qualified"
    insufficient_evidence = "insufficient_evidence"


class ResearchDocument(IdMixin, Base):
    """A source retrieved during one research run: a fetched page, or a search result kept as a snippet."""

    __tablename__ = "research_documents"
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    final_url: Mapped[str | None] = mapped_column(String(2048))
    title: Mapped[str | None] = mapped_column(String(500))
    source_category: Mapped[str] = mapped_column(String(40), nullable=False)
    reliability: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)  # site_crawl | search
    search_query: Mapped[str | None] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    fetch_method: Mapped[str] = mapped_column(String(20), nullable=False)  # http | search_snippet
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    body_text: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("uq_research_documents_run_sha", "run_id", "content_sha256", unique=True,
              postgresql_where=text("content_sha256 IS NOT NULL")),
    )


class CompanyEvidence(IdMixin, Base):
    __tablename__ = "company_evidence"
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("research_documents.id", ondelete="CASCADE"))
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    claim_type: Mapped[str] = mapped_column(String(20), nullable=False)  # fact | inference
    source_category: Mapped[str] = mapped_column(String(40), nullable=False)
    reliability: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    freshness_days: Mapped[int | None] = mapped_column(Integer)
    verbatim_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    criterion_tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("company_evidence.id", ondelete="SET NULL"))
    conflict_group: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document: Mapped[ResearchDocument] = relationship()


class IntentAssessment(IdMixin, Base):
    """Buying intent (Agent 5): independent of ICP fit; orders the queue and informs the email angle."""

    __tablename__ = "intent_assessments"
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    total_score: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False)
    known_max: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    # One entry per signal: score, max, anchor, status known/unknown, evidence_ids, rationale (docs/07 §2).
    signals: Mapped[list] = mapped_column(JSONB, nullable=False)
    band: Mapped[str] = mapped_column(String(10), nullable=False)  # high | medium | low | unknown
    top_trigger: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("company_id", "version"),
                      CheckConstraint("band in ('high','medium','low','unknown')", name="intent_band"))


class IcpAssessment(IdMixin, Base):
    __tablename__ = "icp_assessments"
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    total_score: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False)
    known_max: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    criteria: Mapped[list] = mapped_column(JSONB, nullable=False)
    gates: Mapped[list] = mapped_column(JSONB, nullable=False)
    decision: Mapped[IcpDecision] = mapped_column(_enum(IcpDecision, "icp_decision"), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    # Independent scoring samples ({score, decision, coverage}) and stability flags
    # (split_decision, near_threshold, partial_samples). Added in Milestone 3.
    samples: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    flags: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("company_id", "version"),)


# ---------------------------------------------------------------- contacts (Milestone 3)
class ContactRank(str, enum.Enum):
    primary = "primary"
    alternative = "alternative"
    rejected = "rejected"


class EmailStatus(str, enum.Enum):
    """What is known about an address. `verified` means a verification provider reported it deliverable — it is
    never a guarantee that a mailbox exists. Only `verified` addresses can be sent to without a human override."""

    not_searched = "not_searched"
    not_found = "not_found"
    verified = "verified"
    risky = "risky"
    catch_all = "catch_all"
    unknown = "unknown"
    invalid = "invalid"
    suppressed = "suppressed"


class Contact(IdMixin, TimestampMixin, Base):
    """A decision-maker candidate (Agent 6) and their email (Agent 7). Every contact comes from a cited source."""

    __tablename__ = "contacts"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    role_category: Mapped[str] = mapped_column(String(40), nullable=False)
    seniority: Mapped[str] = mapped_column(String(20), nullable=False)
    # [{document_id, url, category, reliability, excerpt, retrieved_at, published_at}]
    sources: Mapped[list] = mapped_column(JSONB, nullable=False)
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    score: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False)
    score_breakdown: Mapped[list] = mapped_column(JSONB, nullable=False)
    rank: Mapped[ContactRank] = mapped_column(_enum(ContactRank, "contact_rank"), nullable=False)
    rank_reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    email: Mapped[str | None] = mapped_column(String(320))
    email_status: Mapped[EmailStatus] = mapped_column(_enum(EmailStatus, "email_status"), nullable=False,
                                                      server_default=EmailStatus.not_searched.value)
    email_source: Mapped[str | None] = mapped_column(String(40))
    email_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    selected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (
        Index("ix_contacts_company_current", "company_id", "is_current"),
        Index("uq_contacts_ws_email_current", "workspace_id", func.lower(email), unique=True,
              postgresql_where=text("email IS NOT NULL AND is_current")),
    )


class ContactVerification(IdMixin, Base):
    """One provider call while finding or verifying an address. Raw provider payloads are not stored (docs/06)."""

    __tablename__ = "contact_verifications"
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)  # find | verify
    email: Mapped[str | None] = mapped_column(String(320))
    raw_status: Mapped[str | None] = mapped_column(String(60))
    mapped_status: Mapped[EmailStatus | None] = mapped_column(_enum(EmailStatus, "email_status"))
    checks: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ---------------------------------------------------------------- drafting & approval (Milestone 4)
class ClaimKind(str, enum.Enum):
    positioning = "positioning"  # one-line statements of what Sprinto does
    product_claim = "product_claim"  # specific, checkable product statements
    case_study = "case_study"  # customer stories Sprinto names publicly


class ProductClaim(IdMixin, TimestampMixin, Base):
    """Approved Sprinto statements (docs/07 §4). Seeded empty: only an admin enters them; drafts may cite only these."""

    __tablename__ = "product_claims"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    kind: Mapped[ClaimKind] = mapped_column(_enum(ClaimKind, "claim_kind"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)  # not `text`: that would shadow sqlalchemy.text here
    url: Mapped[str | None] = mapped_column(String(1000))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DraftKind(str, enum.Enum):
    first_touch = "first_touch"
    follow_up_1 = "follow_up_1"
    follow_up_2 = "follow_up_2"
    scheduling = "scheduling"  # reply offering meeting times (M6): built from a template, not by the model


class DraftStatus(str, enum.Enum):
    generating = "generating"
    needs_review = "needs_review"  # quality gate passed or failed — a person decides
    approved = "approved"
    rejected = "rejected"
    sending = "sending"
    sent = "sent"
    send_failed = "send_failed"
    cancelled = "cancelled"
    failed = "failed"  # generation failed (model error); nothing to review


class EmailDraft(IdMixin, TimestampMixin, Base):
    __tablename__ = "email_drafts"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_threads.id", ondelete="SET NULL"))  # follow-ups
    kind: Mapped[DraftKind] = mapped_column(_enum(DraftKind, "draft_kind"), nullable=False)
    status: Mapped[DraftStatus] = mapped_column(_enum(DraftStatus, "draft_status"), nullable=False)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Personalisation brief (Agent 8): hooks the draft may use, each tied to evidence ids.
    brief: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    rejected_reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (Index("ix_email_drafts_ws_status", "workspace_id", "status"),)


class DraftVersion(IdMixin, Base):
    """Immutable: a database trigger refuses UPDATE. Every edit, regeneration or recipient change is a new row."""

    __tablename__ = "draft_versions"
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("email_drafts.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    to_email: Mapped[str | None] = mapped_column(String(320))
    to_name: Mapped[str] = mapped_column(String(200), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    author: Mapped[str] = mapped_column(String(10), nullable=False)  # agent | human
    claims: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    quality_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    quality_breakdown: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    hard_failures: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)  # e.g. regeneration instruction or edit reason
    learning_rule_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("draft_versions.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("draft_id", "version_no"),)


class Approval(IdMixin, Base):
    """Approval of one exact draft version, bound to its content hash."""

    __tablename__ = "approvals"
    draft_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("draft_versions.id", ondelete="CASCADE"))
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    override_reason: Mapped[str | None] = mapped_column(Text)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("uq_approvals_active", "draft_version_id", unique=True,
                            postgresql_where=text("revoked_at IS NULL")),)


# ---------------------------------------------------------------- communication (M5)
class ThreadStatus(str, enum.Enum):
    active = "active"  # sent, waiting for a reply; follow-ups may run
    needs_attention = "needs_attention"  # a reply that a person must handle (question, referral, unclear)
    interested = "interested"  # positive reply: scheduling takes over
    meeting_booked = "meeting_booked"
    not_interested = "not_interested"
    opted_out = "opted_out"
    bounced = "bounced"
    closed = "closed"


class MessageDirection(str, enum.Enum):
    outbound = "outbound"
    inbound = "inbound"


class MessageStatus(str, enum.Enum):
    sending = "sending"  # recorded before the provider call; left here only if the outcome is unknown
    sent = "sent"
    failed = "failed"  # the provider refused it: nothing was sent
    received = "received"


class ReplyLabel(str, enum.Enum):
    interested = "interested"
    meeting_request = "meeting_request"
    question = "question"
    not_now = "not_now"
    not_interested = "not_interested"
    opt_out = "opt_out"
    referral = "referral"  # "talk to X instead"
    out_of_office = "out_of_office"
    auto_reply = "auto_reply"
    bounce = "bounce"
    unclear = "unclear"


class FollowUpStatus(str, enum.Enum):
    scheduled = "scheduled"
    drafted = "drafted"  # draft created, waiting for approval in Review Studio
    sent = "sent"
    cancelled = "cancelled"


class EmailThread(IdMixin, TimestampMixin, Base):
    __tablename__ = "email_threads"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="google")
    provider_thread_id: Mapped[str] = mapped_column(String(200), nullable=False)
    mailbox: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[ThreadStatus] = mapped_column(_enum(ThreadStatus, "thread_status"), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(Text)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("workspace_id", "provider_thread_id"),)


class EmailMessage(IdMixin, Base):
    __tablename__ = "email_messages"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"), index=True)
    direction: Mapped[MessageDirection] = mapped_column(_enum(MessageDirection, "message_direction"), nullable=False)
    status: Mapped[MessageStatus] = mapped_column(_enum(MessageStatus, "message_status"), nullable=False)
    # sha256(draft_version_id): one send per approved version, ever.
    idempotency_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    draft_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("draft_versions.id", ondelete="SET NULL"))
    provider_message_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    rfc_message_id: Mapped[str | None] = mapped_column(String(500), index=True)
    from_email: Mapped[str] = mapped_column(String(320), nullable=False)
    to_email: Mapped[str] = mapped_column(String(1000), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    headers: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    sent_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ReplyClassification(IdMixin, Base):
    __tablename__ = "reply_classifications"
    message_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("email_messages.id", ondelete="CASCADE"), index=True)
    label: Mapped[ReplyLabel] = mapped_column(_enum(ReplyLabel, "reply_label"), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))  # verbatim quotes
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))  # return date, referral
    classifier: Mapped[str] = mapped_column(String(16), nullable=False)  # rule | llm | human
    model: Mapped[str | None] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(Text, nullable=False)  # what code did because of it
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FollowUpTask(IdMixin, TimestampMixin, Base):
    __tablename__ = "follow_up_tasks"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"))
    step: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[FollowUpStatus] = mapped_column(_enum(FollowUpStatus, "follow_up_status"), nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    draft_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_drafts.id", ondelete="SET NULL"))
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("thread_id", "step"),)


# ---------------------------------------------------------------- meetings and CRM (M6)
class ProposalStatus(str, enum.Enum):
    drafted = "drafted"  # reply offering times is waiting for approval
    sent = "sent"
    accepted = "accepted"
    cancelled = "cancelled"
    expired = "expired"


class MeetingStatus(str, enum.Enum):
    booking = "booking"  # recorded before the calendar call; reconciled by its key if the outcome is unknown
    booked = "booked"
    declined = "declined"  # the prospect declined the invitation
    cancelled = "cancelled"
    failed = "failed"


class MeetingProposal(IdMixin, TimestampMixin, Base):
    __tablename__ = "meeting_proposals"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"), index=True)
    draft_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_drafts.id", ondelete="SET NULL"))
    slots: Mapped[list] = mapped_column(JSONB, nullable=False)  # [{"start": iso, "end": iso, "label": str}]
    status: Mapped[ProposalStatus] = mapped_column(_enum(ProposalStatus, "proposal_status"), nullable=False)
    accepted_slot: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Meeting(IdMixin, TimestampMixin, Base):
    __tablename__ = "meetings"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("email_threads.id", ondelete="SET NULL"))
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("meeting_proposals.id", ondelete="SET NULL"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    attendee_email: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[MeetingStatus] = mapped_column(_enum(MeetingStatus, "meeting_status"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    provider_event_id: Mapped[str | None] = mapped_column(String(300), unique=True)
    meet_link: Mapped[str | None] = mapped_column(String(500))
    html_link: Mapped[str | None] = mapped_column(String(1000))
    attendee_response: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    booked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CrmEventStatus(str, enum.Enum):
    pending = "pending"  # waiting to be delivered (or for a CRM to be connected)
    sent = "sent"
    failed = "failed"  # gave up after the retry limit; retry by hand
    skipped = "skipped"  # superseded, or nothing to do


class CrmEvent(IdMixin, Base):
    """Transactional outbox: written in the same transaction as the change it describes, delivered later."""

    __tablename__ = "crm_outbox"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    contact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(40), nullable=False)  # contacted | replied | meeting_booked | ...
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[CrmEventStatus] = mapped_column(_enum(CrmEventStatus, "crm_event_status"), nullable=False,
                                                   index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    provider: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    response_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CrmLink(IdMixin, TimestampMixin, Base):
    """Our record ↔ the CRM's record, so repeat deliveries update instead of duplicating."""

    __tablename__ = "crm_links"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)  # company | contact | opportunity
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (UniqueConstraint("workspace_id", "provider", "entity_type", "entity_id"),)


# ---------------------------------------------------------------- M7: learning
class LearningRuleStatus(str, enum.Enum):
    proposed = "proposed"  # waiting for a person; never used in drafting
    active = "active"  # used in drafting prompts
    retired = "retired"  # switched off by a person (can be re-activated: rollback)
    rejected = "rejected"  # a person said no; re-proposed only on new evidence


class LearningExample(IdMixin, Base):
    """One approved draft whose text a reviewer changed: the agent's last version vs the approved version."""

    __tablename__ = "learning_examples"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("email_drafts.id", ondelete="CASCADE"))
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    draft_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    original_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("draft_versions.id", ondelete="CASCADE"))
    edited_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("draft_versions.id", ondelete="CASCADE"),
                                                         unique=True)
    signals: Mapped[list] = mapped_column(JSONB, nullable=False)  # [{key, category, detail}]
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LearningRule(IdMixin, TimestampMixin, Base):
    __tablename__ = "learning_rules"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    rule_key: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)  # the rule as given to the drafting model
    proposed_text: Mapped[str] = mapped_column(Text, nullable=False)  # what the engine wrote, before any edit
    status: Mapped[LearningRuleStatus] = mapped_column(_enum(LearningRuleStatus, "learning_rule_status"),
                                                       nullable=False, index=True)
    supporting_example_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("workspace_id", "rule_key", "version"),
        # At most one active version per rule.
        Index("uq_learning_rules_one_active", "workspace_id", "rule_key", unique=True,
              postgresql_where=text("status = 'active'")),
    )
