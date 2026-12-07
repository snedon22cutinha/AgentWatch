"""Application settings, loaded from environment variables (and an optional .env file)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Required: no default so a missing secret fails fast instead of running insecurely.
    secret_key: SecretStr
    access_token_expire_minutes: int = 15
    # Length of a signed-in session: refreshing does not extend it.
    refresh_token_expire_days: int = Field(default=14, ge=1, le=90)
    # Send the refresh cookie over HTTPS only. Unset = true in production.
    refresh_cookie_secure: bool | None = None

    # Comma-separated exact origins (scheme://host[:port]). "*" is refused.
    cors_origins: str = "http://localhost:5173"

    # --- Limits (0 disables a rate limit) ------------------------------------------------------
    ingest_rate_limit_per_minute: int = Field(default=600, ge=0)  # requests per project
    auth_rate_limit_per_minute: int = Field(default=10, ge=0)  # login/register attempts
    max_request_bytes: int = Field(default=256 * 1024, ge=1024)  # all routes except ingestion

    # Database: either DATABASE_URL, or the individual POSTGRES_* values.
    database_url: str | None = None
    postgres_user: str = "agentwatch"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "agentwatch"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    redis_url: str | None = None
    # Celery broker / result backend; default to REDIS_URL when unset.
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    # --- Quality evaluation (LLM-as-judge) ---------------------------------------------------
    # OFF by default: it sends span inputs/outputs to an external provider and costs money.
    # When disabled no evaluation runs are created and no scores are produced.
    evaluation_enabled: bool = False
    evaluator_provider: Literal["gemini"] = "gemini"
    evaluator_model: str | None = None
    evaluator_api_key: SecretStr | None = None
    evaluator_timeout_seconds: float = 30.0
    # Fraction of eligible LLM spans evaluated automatically (deterministic per span).
    evaluation_sample_rate: float = 1.0
    # Hard cap on judge calls per span (one call per attempt, counted in the DB before the call).
    evaluation_max_attempts: int = 3
    # Characters of span input / output sent to the judge (longer text is truncated).
    evaluation_max_chars: int = 8000
    # Celery per-worker rate limit for judge calls, e.g. "30/m". Empty = unlimited.
    evaluation_rate_limit: str = "30/m"

    @field_validator("refresh_cookie_secure", mode="before")
    @classmethod
    def _blank_is_unset(cls, v: object) -> object:
        return None if v == "" else v  # Compose passes an unset variable as an empty string

    @field_validator("secret_key")
    @classmethod
    def _secret_key_strong_enough(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters")
        return v

    @field_validator("access_token_expire_minutes")
    @classmethod
    def _positive_expiry(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be positive")
        return v

    @field_validator("cors_origins")
    @classmethod
    def _exact_origins(cls, v: str) -> str:
        for origin in (o.strip() for o in v.split(",") if o.strip()):
            if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+", origin):
                raise ValueError(
                    "CORS_ORIGINS must list exact origins like https://app.example.com "
                    "(no wildcard, path or trailing slash)"
                )
        return v

    @field_validator("evaluation_sample_rate")
    @classmethod
    def _rate_in_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("EVALUATION_SAMPLE_RATE must be between 0.0 and 1.0")
        return v

    @field_validator("evaluation_max_attempts")
    @classmethod
    def _attempts_range(cls, v: int) -> int:
        if not 1 <= v <= 10:
            raise ValueError("EVALUATION_MAX_ATTEMPTS must be between 1 and 10")
        return v

    @field_validator("evaluation_max_chars")
    @classmethod
    def _chars_range(cls, v: int) -> int:
        if not 100 <= v <= 100_000:
            raise ValueError("EVALUATION_MAX_CHARS must be between 100 and 100000")
        return v

    @field_validator("evaluator_timeout_seconds")
    @classmethod
    def _timeout_range(cls, v: float) -> float:
        if not 1 <= v <= 300:
            raise ValueError("EVALUATOR_TIMEOUT_SECONDS must be between 1 and 300")
        return v

    @field_validator("evaluator_model")
    @classmethod
    def _model_name(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().removeprefix("models/")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", v):
            raise ValueError("EVALUATOR_MODEL contains unsupported characters")
        return v

    @model_validator(mode="after")
    def _evaluation_configured(self) -> Settings:
        if self.evaluation_enabled:
            missing = []
            if not self.evaluator_model:
                missing.append("EVALUATOR_MODEL")
            if self.evaluator_api_key is None or not self.evaluator_api_key.get_secret_value():
                missing.append("EVALUATOR_API_KEY")
            if missing:
                raise ValueError("EVALUATION_ENABLED=true requires " + ", ".join(missing))
        return self

    @property
    def cookie_secure(self) -> bool:
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return self.environment == "production"

    @property
    def broker_url(self) -> str | None:
        return self.celery_broker_url or self.redis_url

    @property
    def sync_database_url(self) -> str:
        """SQLAlchemy URL using the psycopg (v3) driver, for Celery workers."""
        url = self.async_database_url
        return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def async_database_url(self) -> str:
        """SQLAlchemy URL using the asyncpg driver."""
        if self.database_url:
            url = self.database_url
            for prefix in ("postgresql://", "postgres://", "postgresql+psycopg://"):
                if url.startswith(prefix):
                    return "postgresql+asyncpg://" + url[len(prefix) :]
            return url
        from sqlalchemy.engine import URL

        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value() or None,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
