"""Typed application settings, read from environment variables and an optional .env file.

Every database connection is derived from one owner URL (DATABASE_URL, as copied from the
Neon dashboard). Role passwords are HMACs of the owner password, so rotating it and
re-running ``scripts.db_bootstrap apply`` re-passwords every role consistently.
"""

import hashlib
import hmac
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    PrivateAttr,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
Role = Literal["wf_owner", "wf_app", "wf_worker", "wf_platform"]
ROLES: tuple[Role, ...] = ("wf_owner", "wf_app", "wf_worker", "wf_platform")
DEV_DATABASE = "workflow_engine"
TEST_DATABASE = "workflow_engine_test"

_DRIVER = "postgresql+psycopg"
_ACCEPTED_DRIVERS = {"postgresql", _DRIVER}
_POOLER_SUFFIX = "-pooler"


def normalise_database_url(url: str) -> tuple[str, bool]:
    """Return the URL with the psycopg driver and Neon's direct host, and whether the host changed.

    The pooler (PgBouncer, transaction mode) is avoided because migrations and the bootstrap
    need session-level features it does not support.
    """
    if not url.strip():
        raise ValueError("is empty")
    parsed = _parse(url)
    if parsed.drivername not in _ACCEPTED_DRIVERS:
        raise ValueError("must start with postgresql:// or postgresql+psycopg://")
    if not parsed.host:
        raise ValueError("must include a host")
    host = parsed.host.replace(_POOLER_SUFFIX, "", 1)
    normalised = parsed.set(drivername=_DRIVER, host=host)
    return normalised.render_as_string(hide_password=False), host != parsed.host


def role_password(admin_password: str, role: str) -> str:
    return hmac.new(admin_password.encode(), role.encode(), hashlib.sha256).hexdigest()


def derive_role_url(admin_url: str, role: str, database: str) -> str:
    """Same host and query parameters as the owner URL, with the role's own login and database."""
    parsed = _parse(admin_url)
    if not parsed.password:
        raise ValueError("must include the owner's password")
    derived = parsed.set(
        username=role, password=role_password(parsed.password, role), database=database
    )
    return derived.render_as_string(hide_password=False)


def _parse(url: str) -> URL:
    try:
        return make_url(url)
    except ArgumentError:
        # SQLAlchemy's message quotes the whole URL, password included, so it is not chained.
        raise ValueError("is not a valid database URL") from None


class DatabaseSettings(BaseSettings):
    """Database connection settings, shared by the API, migrations and the bootstrap script."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr
    # Optional overrides; when unset, the URL is derived from database_url.
    database_url_owner: SecretStr | None = None
    database_url_app: SecretStr | None = None
    database_url_worker: SecretStr | None = None
    database_url_platform: SecretStr | None = None
    test_database_url_owner: SecretStr | None = None
    test_database_url_app: SecretStr | None = None
    test_database_url_worker: SecretStr | None = None
    test_database_url_platform: SecretStr | None = None

    _pooler_host_replaced: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def normalise_urls(self) -> Self:
        for name in type(self).model_fields:
            value = getattr(self, name)
            if "database_url" not in name or value is None:
                continue
            try:
                url, replaced = normalise_database_url(value.get_secret_value())
            except ValueError as exc:
                raise ValueError(f"{name.upper()} {exc}") from None
            setattr(self, name, SecretStr(url))
            self._pooler_host_replaced |= replaced
        if not make_url(self.database_url.get_secret_value()).password:
            raise ValueError("DATABASE_URL must include the owner's password")
        return self

    @property
    def pooler_host_replaced(self) -> bool:
        return self._pooler_host_replaced

    def role_url(self, role: Role, *, test: bool = False) -> SecretStr:
        override: SecretStr | None = getattr(self, _override_field(role, test=test))
        if override is not None:
            return override
        database = TEST_DATABASE if test else DEV_DATABASE
        return SecretStr(derive_role_url(self.database_url.get_secret_value(), role, database))

    def role_url_source(self, role: Role, *, test: bool = False) -> str:
        """Where a role URL comes from, for messages: the override variable or 'derived'."""
        field = _override_field(role, test=test)
        return field.upper() if getattr(self, field) is not None else "derived from DATABASE_URL"


def _override_field(role: Role, *, test: bool) -> str:
    return f"{'test_' if test else ''}database_url_{role.removeprefix('wf_')}"


AiProvider = Literal["groq", "gemini", "nvidia"]


class Settings(DatabaseSettings):
    # NoDecode: the env value is a comma-separated list, not JSON.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    log_level: LogLevel = "INFO"
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_expire_minutes: int = Field(default=480, ge=1)
    # Derives each run's external poll token, so it never has to be stored (ARCHITECTURE §8).
    poll_token_secret: SecretStr = Field(min_length=32)
    sync_wait_seconds: float = Field(default=30, gt=0, le=120)
    sync_max_concurrent: int = Field(default=20, ge=1)
    upload_dir: Path = Path("uploads")
    # Runs the worker loop on a thread inside the API, for hosts with no separate worker
    # service (one API process only). Locally the worker stays its own process.
    run_worker_in_api: bool = False
    # AI Architect (M8). Only the selected provider's key is needed; without it the rest of the
    # app works and the AI endpoints answer 503.
    ai_provider: AiProvider = "groq"
    # Failover priority after AI_PROVIDER; a provider missing here or without a key is unused.
    ai_provider_order: Annotated[list[AiProvider], NoDecode] = ["groq", "gemini", "nvidia"]
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    # Tried right after the provider's main model; blank (Groq's default) moves straight on to
    # the next provider. Groq limits each model separately, so a second Groq model would work.
    groq_fallback_model: str = ""
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    # NVIDIA's hosted API (OpenAI-compatible). Reasoning defaults to "high" there, which is
    # slow and eats the output budget; "low" is enough for workflow design.
    nvidia_api_key: SecretStr | None = None
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_fallback_model: str = ""
    nvidia_reasoning_effort: Literal["none", "low", "high"] = "low"
    # The account's request limit, enforced before calling so a burst fails over instead of
    # being refused by NVIDIA. Counted per API process.
    nvidia_requests_per_minute: int = Field(default=40, ge=1, le=1000)
    ai_timeout_seconds: float = Field(default=45, gt=0, le=120)
    # Reasoning models think inside this budget too; a reply that hits it is reported as cut off.
    ai_max_output_tokens: int = Field(default=8192, ge=1024, le=65536)
    # Groq strict mode is documented as constrained decoding, but with gpt-oss-20b and this
    # schema every sampled strict call (4 of 4, Dec 2026) still came back json_validate_failed,
    # against 1 of 4 in best-effort mode, so it is opt-in.
    groq_strict_output: bool = False
    # API roots, overridable for a proxy or regional endpoint; blank means the official one.
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"

    @field_validator("ai_provider_order", mode="before")
    @classmethod
    def split_provider_order(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if not isinstance(value, list):
            return value
        names = [str(item).strip().lower() for item in value if str(item).strip()]
        if not names:
            raise ValueError("AI_PROVIDER_ORDER must list at least one provider")
        if len(set(names)) != len(names):
            raise ValueError("AI_PROVIDER_ORDER lists a provider twice")
        return names

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if not isinstance(value, list):
            return value
        # Browsers send Origin without a trailing slash, so "http://host/" would never match.
        origins = [str(item).strip().rstrip("/") for item in value]
        origins = [origin for origin in origins if origin]
        if not origins:
            raise ValueError("CORS_ORIGINS must list at least one origin")
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must list explicit origins, not '*'")
        return origins

    @field_validator("groq_api_key", "gemini_api_key", "nvidia_api_key", mode="before")
    @classmethod
    def blank_key_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("groq_model", "gemini_model", "nvidia_model", mode="before")
    @classmethod
    def blank_model_is_default(cls, value: object, info: ValidationInfo) -> object:
        if isinstance(value, str) and not value.strip():
            return cls.model_fields[info.field_name].default
        return value

    @field_validator("groq_base_url", "gemini_base_url", "nvidia_base_url", mode="before")
    @classmethod
    def provider_base_url(cls, value: object, info: ValidationInfo) -> object:
        if not isinstance(value, str):
            return value
        url = value.strip().rstrip("/") or cls.model_fields[info.field_name].default
        if not url.startswith(("https://", "http://")):
            raise ValueError(f"{info.field_name.upper()} must be an http(s) URL")
        return url

    @field_validator("nvidia_reasoning_effort", mode="before")
    @classmethod
    def normalise_reasoning_effort(cls, value: object) -> object:
        return value.strip().lower() or "low" if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalise_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
