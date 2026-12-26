import hashlib
import hmac
import logging
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy.engine import make_url

from app.core.config import (
    ROLES,
    DatabaseSettings,
    Settings,
    derive_role_url,
    normalise_database_url,
    role_password,
)
from app.main import create_app

ADMIN_PASSWORD = "Adm1n-s3cret"
ADMIN_URL = (
    f"postgresql://neondb_owner:{ADMIN_PASSWORD}@ep-cool-1234.us-east-2.aws.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)
POOLER_URL = ADMIN_URL.replace("ep-cool-1234.", "ep-cool-1234-pooler.")
REQUIRED = {"DATABASE_URL": ADMIN_URL, "JWT_SECRET": "j" * 32, "POLL_TOKEN_SECRET": "p" * 32}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def set_env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in {**REQUIRED, **values}.items():
        monkeypatch.setenv(name, value)


def expected_password(role: str, admin_password: str = ADMIN_PASSWORD) -> str:
    return hmac.new(admin_password.encode(), role.encode(), hashlib.sha256).hexdigest()


# --- URL normalisation ---------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["postgresql", "postgresql+psycopg"])
def test_scheme_is_normalised_to_psycopg(scheme: str) -> None:
    url, replaced = normalise_database_url(ADMIN_URL.replace("postgresql", scheme, 1))

    assert url.startswith("postgresql+psycopg://neondb_owner:")
    assert replaced is False


def test_other_schemes_are_rejected_without_echoing_the_url() -> None:
    with pytest.raises(ValueError, match="must start with postgresql") as raised:
        normalise_database_url(ADMIN_URL.replace("postgresql", "mysql", 1))

    assert ADMIN_PASSWORD not in str(raised.value)


def test_unparseable_url_error_hides_the_input() -> None:
    with pytest.raises(ValueError, match="not a valid database URL") as raised:
        normalise_database_url(f"not a url {ADMIN_PASSWORD}")

    assert ADMIN_PASSWORD not in str(raised.value)
    assert raised.value.__cause__ is None


def test_empty_url_is_reported_as_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, DATABASE_URL="")

    with pytest.raises(ValidationError, match="DATABASE_URL is empty"):
        Settings(_env_file=None)


def test_pooler_host_is_replaced_by_direct_host() -> None:
    url, replaced = normalise_database_url(POOLER_URL)

    assert make_url(url).host == "ep-cool-1234.us-east-2.aws.neon.tech"
    assert replaced is True


# --- Role derivation -----------------------------------------------------------------


def test_role_password_is_hmac_sha256_hex_of_role_name() -> None:
    assert role_password(ADMIN_PASSWORD, "wf_app") == expected_password("wf_app")


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    ("test", "database"), [(False, "workflow_engine"), (True, "workflow_engine_test")]
)
def test_role_urls_are_derived_per_role_and_database(role: str, test: bool, database: str) -> None:
    settings = DatabaseSettings(_env_file=None, database_url=ADMIN_URL)

    url = make_url(settings.role_url(role, test=test).get_secret_value())

    assert url.drivername == "postgresql+psycopg"
    assert url.username == role
    assert url.password == expected_password(role)
    assert url.host == "ep-cool-1234.us-east-2.aws.neon.tech"
    assert url.database == database
    assert dict(url.query) == {"sslmode": "require", "channel_binding": "require"}


def test_derived_urls_use_the_direct_host_when_given_a_pooler_url() -> None:
    settings = DatabaseSettings(_env_file=None, database_url=POOLER_URL)

    assert settings.pooler_host_replaced is True
    for role in ROLES:
        assert "-pooler" not in settings.role_url(role).get_secret_value()


def test_derivation_is_deterministic_and_distinct_per_role() -> None:
    first = [derive_role_url(ADMIN_URL, role, "workflow_engine") for role in ROLES]
    second = [derive_role_url(ADMIN_URL, role, "workflow_engine") for role in ROLES]

    assert first == second
    assert len({make_url(url).password for url in first}) == len(ROLES)


def test_rotating_the_admin_password_changes_every_role_password() -> None:
    rotated = ADMIN_URL.replace(ADMIN_PASSWORD, "rotated-pw")

    for role in ROLES:
        assert make_url(derive_role_url(rotated, role, "x")).password == expected_password(
            role, "rotated-pw"
        )


def test_explicit_overrides_win(monkeypatch: pytest.MonkeyPatch) -> None:
    override = "postgresql://wf_app:own-pw@other-host.neon.tech/custom_db?sslmode=require"
    set_env(monkeypatch, DATABASE_URL_APP=override, TEST_DATABASE_URL_WORKER=override)

    settings = Settings(_env_file=None)

    app_url = settings.role_url("wf_app").get_secret_value()
    assert app_url == override.replace("postgresql://", "postgresql+psycopg://")
    assert settings.role_url("wf_worker", test=True).get_secret_value() == app_url
    assert settings.role_url_source("wf_app") == "DATABASE_URL_APP"
    derived_worker = make_url(settings.role_url("wf_worker").get_secret_value())
    assert derived_worker.password == expected_password("wf_worker")
    assert settings.role_url_source("wf_worker") == "derived from DATABASE_URL"


def test_admin_url_without_password_is_rejected() -> None:
    with pytest.raises(ValidationError, match="owner's password"):
        DatabaseSettings(_env_file=None, database_url="postgresql://neondb_owner@host/neondb")


# --- Secrets never leak --------------------------------------------------------------


def test_secrets_are_not_in_repr_or_str() -> None:
    settings = Settings(
        _env_file=None, database_url=ADMIN_URL, jwt_secret="s" * 32, poll_token_secret="t" * 32
    )

    for text in (repr(settings), str(settings), repr(settings.role_url("wf_app"))):
        assert ADMIN_PASSWORD not in text
        assert expected_password("wf_app") not in text
        assert "s" * 32 not in text
        assert "t" * 32 not in text


def test_validation_errors_do_not_echo_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, DATABASE_URL=ADMIN_URL.replace("postgresql", "mysql", 1))

    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None)

    assert "DATABASE_URL must start with postgresql" in str(raised.value)
    assert ADMIN_PASSWORD not in str(raised.value)
    assert "neon.tech" not in str(raised.value)


def test_jwt_secret_must_be_at_least_32_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, JWT_SECRET="tiny-s3cret")

    with pytest.raises(ValidationError, match="JWT_SECRET|jwt_secret") as raised:
        Settings(_env_file=None)

    assert "tiny-s3cret" not in str(raised.value)


# --- Other settings ------------------------------------------------------------------


def test_poll_token_secret_is_required_and_long(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, POLL_TOKEN_SECRET="short")

    with pytest.raises(ValidationError, match="poll_token_secret"):
        Settings(_env_file=None)


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.log_level == "INFO"
    assert settings.jwt_expire_minutes == 480
    assert settings.upload_dir == Path("uploads")
    assert isinstance(settings.jwt_secret, SecretStr)
    assert isinstance(settings.poll_token_secret, SecretStr)
    assert (settings.sync_wait_seconds, settings.sync_max_concurrent) == (30, 20)


def test_cors_origins_parses_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, CORS_ORIGINS="http://localhost:5173, http://127.0.0.1:5173/ ,")

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_cors_origins_rejects_empty_value(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, CORS_ORIGINS=" , ")

    with pytest.raises(ValidationError, match="at least one origin"):
        Settings(_env_file=None)


def test_cors_origins_rejects_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, CORS_ORIGINS="*")

    with pytest.raises(ValidationError, match="explicit origins"):
        Settings(_env_file=None)


def test_log_level_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, LOG_LEVEL="debug")

    assert Settings(_env_file=None).log_level == "DEBUG"


def test_log_level_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, LOG_LEVEL="LOUD")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_reads_env_file_and_ignores_unrelated_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"DATABASE_URL={ADMIN_URL}\n"
        f"JWT_SECRET={'k' * 32}\n"
        f"POLL_TOKEN_SECRET={'q' * 32}\n"
        "CORS_ORIGINS=http://a.test,http://b.test\n"
        "LOG_LEVEL=WARNING\n"
        "SOMETHING_ELSE=ignored\n"
    )

    settings = Settings(_env_file=env_file)

    assert settings.cors_origins == ["http://a.test", "http://b.test"]
    assert settings.log_level == "WARNING"
    assert make_url(settings.database_url.get_secret_value()).drivername == "postgresql+psycopg"


def test_pooler_replacement_is_logged_once_without_the_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        create_app(
            Settings(
                _env_file=None,
                database_url=POOLER_URL,
                jwt_secret="j" * 32,
                poll_token_secret="p" * 32,
            )
        )

    events = [r for r in caplog.records if r.getMessage() == "config.pooler_host_replaced"]
    assert len(events) == 1
    assert events[0].levelno == logging.WARNING
    assert "neon.tech" not in caplog.text
    assert ADMIN_PASSWORD not in caplog.text
