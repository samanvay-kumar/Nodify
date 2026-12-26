"""Dev-only echo receiver for demos: POST /mock/{name}?fail_first=N (ARCHITECTURE §9.2).

The first N calls carrying the same X-Idempotency-Key (one webhook node of one run) get 503,
later ones 200, so retries and the failure branch can be shown without an external service.
Counters live in memory and reset when the API restarts.
"""

import threading
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, Query
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/mock", tags=["dev"])

_MAX_KEYS = 10_000
_calls: OrderedDict[str, int] = OrderedDict()
_lock = threading.Lock()


def _count_call(key: str) -> int:
    with _lock:
        count = _calls.pop(key, 0) + 1
        _calls[key] = count
        while len(_calls) > _MAX_KEYS:
            _calls.popitem(last=False)
        return count


@router.post("/{name}", operation_id="mockReceiver")
def mock_receiver(
    name: str,
    body: Annotated[Any, Body()] = None,
    fail_first: Annotated[int, Query(ge=0, le=100)] = 0,
    idempotency_key: Annotated[str | None, Header(alias="X-Idempotency-Key")] = None,
    signature: Annotated[str | None, Header(alias="X-Webhook-Signature")] = None,
) -> JSONResponse:
    attempt = _count_call(f"{name}:{idempotency_key or ''}")
    status = 503 if attempt <= fail_first else 200
    content = {
        "mock": name,
        "attempt": attempt,
        "signed": signature is not None,
        "received": body,
    }
    return JSONResponse(content, status_code=status)
