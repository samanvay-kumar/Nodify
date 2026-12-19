"""Structured runtime logging: one `<UTC time> <LEVEL> <component> <event> key=value` line each.

Application code logs through ``log_event``. Lines from libraries (uvicorn) keep their
own message text but share the same prefix, so every line of a process looks alike.
"""

import json
import logging
import sys
from datetime import UTC, datetime

# Marks the handler installed here, so reconfiguring replaces it without touching others.
_HANDLER_MARKER = "_workflow_engine_handler"
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
_HEALTH_PATH = "/api/health"


class KeyValueFormatter(logging.Formatter):
    def __init__(self, component: str) -> None:
        super().__init__()
        self.component = component

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = f"{timestamp} {record.levelname} {self.component} {record.getMessage()}"
        fields = getattr(record, "event_fields", None)
        if fields:
            pairs = " ".join(
                f"{key}={_format_value(value)}"
                for key, value in fields.items()
                if value is not None
            )
            if pairs:
                line = f"{line} {pairs}"
        if record.exc_info:
            line = f"{line}\n{self.formatException(record.exc_info)}"
        return line


def _format_value(value: object) -> str:
    text = str(value)
    if text == "" or any(char.isspace() or char in '"=' for char in text):
        return json.dumps(text)
    return text


class HealthCheckAccessFilter(logging.Filter):
    """Drops uvicorn access lines for successful health checks, which are polled routinely.

    Failed or unusual requests to the health path are kept: they are not routine.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn.access args: (client_addr, method, full_path, http_version, status_code)
        args = record.args
        if not (isinstance(args, tuple) and len(args) == 5):
            return True
        _, method, full_path, _, status_code = args
        is_routine_check = (
            method == "GET"
            and isinstance(full_path, str)
            and full_path.split("?", 1)[0] == _HEALTH_PATH
            and isinstance(status_code, int)
            and status_code < 400
        )
        return not is_routine_check


def log_event(logger: logging.Logger, level: int, event: str, **fields: object) -> None:
    """Log one event. ``event`` is a stable dotted name; fields set to None are omitted."""
    logger.log(level, event, extra={"event_fields": fields})


def configure_logging(level: str, component: str) -> None:
    """Send all records, including uvicorn's, through one stdout handler in the shared format."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(KeyValueFormatter(component))
    setattr(handler, _HANDLER_MARKER, True)

    root = logging.getLogger()
    for existing in [h for h in root.handlers if getattr(h, _HANDLER_MARKER, False)]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)

    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, HealthCheckAccessFilter) for f in access_logger.filters):
        access_logger.addFilter(HealthCheckAccessFilter())
