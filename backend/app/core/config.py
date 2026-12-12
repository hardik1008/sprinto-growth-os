from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Values come from the environment or a local .env file.

    Only infrastructure settings live here. Provider credentials are entered per workspace
    in the Integrations page and stored encrypted in the database.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    environment: str = Field(default="development", alias="APP_ENV")
    database_url: str = Field(alias="DATABASE_URL")
    secret_key: str = Field(alias="APP_SECRET_KEY", min_length=32)
    # Comma-separated Fernet keys; the first encrypts, all decrypt (rotation).
    encryption_keys: str = Field(alias="APP_ENCRYPTION_KEY")
    session_ttl_hours: int = Field(default=12, alias="SESSION_TTL_HOURS")
    allow_open_registration: bool = Field(default=False, alias="ALLOW_OPEN_REGISTRATION")
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Background jobs (Milestone 2). Eager mode runs jobs inline — tests only.
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    jobs_eager: bool = Field(default=False, alias="JOBS_EAGER")

    # Research fetcher. Set when outbound traffic must go through an egress proxy that cannot be
    # bypassed; the proxy then resolves DNS and must itself block private address ranges.
    research_user_agent: str = Field(
        default="SprintoGrowthOS-Research/0.2 (+evidence collection; respects robots.txt)",
        alias="RESEARCH_USER_AGENT",
    )
    research_max_pages: int = 8
    research_max_bytes: int = 2 * 1024 * 1024
    research_max_searches: int = 4
    # Independent ICP scoring calls per run; the median is kept (Milestone 3). 1 disables sampling.
    icp_scoring_samples: int = Field(default=3, ge=1, le=5, alias="ICP_SCORING_SAMPLES")
    # After a qualified / needs-review decision, start decision-maker discovery automatically.
    auto_discover_contacts: bool = Field(default=True, alias="AUTO_DISCOVER_CONTACTS")
    # Seconds to wait before retrying a homepage that timed out or failed at the network level.
    research_retry_delay: float = 3.0

    # Public URL of the web app (the Next.js server). Used for the Google OAuth redirect URI, which goes through
    # the /api proxy, and to return the browser to the Integrations page afterwards.
    app_public_url: str = Field(default="http://localhost:3000", alias="APP_PUBLIC_URL")
    # Mailbox sync and follow-up scheduler periods (Celery beat), in seconds.
    mail_sync_seconds: int = Field(default=300, alias="MAIL_SYNC_SECONDS")
    followup_tick_seconds: int = Field(default=900, alias="FOLLOWUP_TICK_SECONDS")

    # Per-session limits on state-changing API calls, per minute (0 turns a limit off).
    rate_limit_writes_per_minute: int = Field(default=120, alias="RATE_LIMIT_WRITES_PER_MINUTE")
    rate_limit_expensive_per_minute: int = Field(default=20, alias="RATE_LIMIT_EXPENSIVE_PER_MINUTE")
    # Data retention, in days (0 keeps forever). Evidence excerpts and audit logs are kept regardless.
    retention_research_text_days: int = Field(default=180, alias="RETENTION_RESEARCH_TEXT_DAYS")
    retention_usage_days: int = Field(default=400, alias="RETENTION_USAGE_DAYS")
    retention_run_events_days: int = Field(default=365, alias="RETENTION_RUN_EVENTS_DAYS")

    # Intake limits
    intake_max_rows: int = 500
    intake_max_bytes: int = 2 * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
