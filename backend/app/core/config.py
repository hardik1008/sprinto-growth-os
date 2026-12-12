from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Values come from the environment or a local .env file.

    Only infrastructure settings live here. Provider credentials are entered per workspace
    in the Integrations page and stored encrypted in the database.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = Field(default="development", alias="APP_ENV")
    database_url: str = Field(alias="DATABASE_URL")
    secret_key: str = Field(alias="APP_SECRET_KEY", min_length=32)
    # Comma-separated Fernet keys; the first encrypts, all decrypt (rotation).
    encryption_keys: str = Field(alias="APP_ENCRYPTION_KEY")
    session_ttl_hours: int = Field(default=12, alias="SESSION_TTL_HOURS")
    allow_open_registration: bool = Field(default=False, alias="ALLOW_OPEN_REGISTRATION")
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Intake limits
    intake_max_rows: int = 500
    intake_max_bytes: int = 2 * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
