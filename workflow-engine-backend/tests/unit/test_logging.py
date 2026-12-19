import logging
import re

import pytest

from app.core.logging import HealthCheckAccessFilter, KeyValueFormatter, log_event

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
