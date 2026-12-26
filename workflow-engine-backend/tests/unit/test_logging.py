import logging
import re

import pytest

from app.core.logging import (
    HealthCheckAccessFilter,
    HookTokenAccessFilter,
    KeyValueFormatter,
    configure_logging,
    log_event,
)

LINE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z (?P<rest>.*)$")


def make_record(msg: str, *, args: tuple = (), **attrs: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, args, None)
    for name, value in attrs.items():
        setattr(record, name, value)
    return record


def test_formats_event_as_key_value_line() -> None:
    formatter = KeyValueFormatter(component="worker")
    record = make_record(
        "webhook.retry_scheduled",
        event_fields={"run_id": "r42", "http_status": 503, "reason": "bad gateway", "skip": None},
    )

    match = LINE.match(formatter.format(record))

    assert match is not None
    assert match["rest"] == (
        'INFO worker webhook.retry_scheduled run_id=r42 http_status=503 reason="bad gateway"'
    )


def test_formats_plain_third_party_message() -> None:
    formatter = KeyValueFormatter(component="api")
    record = make_record("Started server process [%d]", args=(123,))

    match = LINE.match(formatter.format(record))

    assert match is not None
    assert match["rest"] == "INFO api Started server process [123]"


def test_timestamp_is_utc() -> None:
    formatter = KeyValueFormatter(component="api")
    record = make_record("event.name", event_fields={})
    record.created = 0.0

    assert formatter.format(record).startswith("1970-01-01T00:00:00Z ")


def test_log_event_attaches_fields(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("test.events")

    with caplog.at_level(logging.INFO):
        log_event(logger, logging.WARNING, "thing.happened", tenant_id="t1")

    [record] = caplog.records
    assert record.getMessage() == "thing.happened"
    assert record.levelno == logging.WARNING
    assert record.event_fields == {"tenant_id": "t1"}


@pytest.mark.parametrize(
    ("method", "path", "status", "kept"),
    [
        ("GET", "/api/health", 200, False),
        ("GET", "/api/health?x=1", 200, False),
        ("POST", "/api/health", 405, True),
        ("GET", "/api/health", 500, True),
        ("GET", "/api/workflows", 200, True),
    ],
)
def test_only_successful_health_checks_are_dropped(
    method: str, path: str, status: int, kept: bool
) -> None:
    # uvicorn.access args: (client_addr, method, full_path, http_version, status_code)
    record = make_record(
        '%s - "%s %s HTTP/%s" %d', args=("127.0.0.1:5", method, path, "1.1", status)
    )

    assert HealthCheckAccessFilter().filter(record) is kept


def test_hook_token_is_masked_in_access_lines() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "POST", "/hooks/t-1/s3cr3t-token/runs/r-9?mode=sync", "1.1", 202),
        None,
    )

    assert HookTokenAccessFilter().filter(record) is True
    assert "s3cr3t-token" not in record.getMessage()
    assert "/hooks/t-1/***/runs/r-9?mode=sync" in record.getMessage()


def test_http_client_request_lines_are_silenced() -> None:
    configure_logging("DEBUG", component="test")

    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx").isEnabledFor(logging.WARNING)
