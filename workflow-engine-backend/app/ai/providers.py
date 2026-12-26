"""LLM providers for AI Architect: one JSON-returning call, behind a two-method interface.

Groq, Gemini and NVIDIA are called over their REST APIs with httpx (already a dependency), so no
provider SDK is needed. Each asks for provider-native structured output against the JSON
Schema the agent passes in; the agent still validates every reply with Pydantic, and Groq's
own schema rejections are handed back for that validation instead of being discarded.
Failures become ``ProviderError`` with a stable code and, for an unusable reply, a ``kind``
saying why, never the provider's raw body, which may echo the prompt.

``FallbackChain`` tries the configured models in order when one is rate-limited, unreachable,
slow or refuses the key, and skips a rate-limited model until its retry-after has passed.
"""

import json
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings
from app.core.logging import log_event

logger = logging.getLogger(__name__)
ChatRole = Literal["user", "assistant"]
ErrorCode = Literal["timeout", "rate_limited", "unavailable", "rejected", "malformed"]
# Why a "malformed" reply was unusable; each is logged and drives a different repair prompt.
OutputFailure = Literal["empty", "truncated", "invalid_json", "schema_mismatch", "no_content"]

_TEMPERATURE = 0.2
# A malformed reply is the model's fault, not the provider's: the agent's repair step handles it.
# How long a model is skipped after each kind of failure, unless the provider says when to
# come back (Retry-After or Groq's reset headers). A malformed reply is not here: it is the
# model's output, not the provider's state, so the agent's repair step handles it.
_COOLDOWN = {"rate_limited": 30.0, "unavailable": 30.0, "timeout": 60.0, "rejected": 300.0}
_MAX_COOLDOWN = 300.0


@dataclass(frozen=True)
class ChatMessage:
    role: ChatRole
    content: str


@dataclass(frozen=True)
class Completion:
    """A parsed JSON reply plus the call's metadata, which is safe to log."""

    data: dict[str, Any]
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    # Set by FallbackChain: the model that answered this call, which may not be the first.
    provider: str | None = None
    model: str | None = None


class ProviderError(Exception):
    """A provider call that produced no usable reply. ``code`` is safe to log and to show.

    For ``malformed``: ``kind`` says why, and ``generation`` holds the model's JSON object when
    the provider rejected it against the schema, so the agent can validate it and name the
    exact fields. ``detail`` is the provider's own error code, never its message.
    """

    def __init__(
        self,
        code: ErrorCode,
        reason: str,
        retry_after: float | None = None,
        *,
        kind: OutputFailure | None = None,
        detail: str | None = None,
        generation: dict[str, Any] | None = None,
        finish_reason: str | None = None,
        output_tokens: int | None = None,
    ) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.retry_after = retry_after
        self.kind = kind
        self.detail = detail
        self.generation = generation
        self.finish_reason = finish_reason
        self.output_tokens = output_tokens


class Provider(Protocol):
    name: str
    model: str

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        """The model's reply as a JSON object; raises ProviderError."""
        ...


class _HttpProvider:
    name = ""

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout: float,
        base_url: str,
        max_output_tokens: int = 8192,
    ) -> None:
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self._max_output_tokens = max_output_tokens

    def _post(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(url, headers=headers, json=body, timeout=self._timeout)
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", f"{self.name} did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("unavailable", f"{self.name} could not be reached") from exc
        status = response.status_code
        if status == 202:
            # NVIDIA (NVCF) answers 202 when the result is not ready within the request.
            raise ProviderError(
                "timeout", f"{self.name} is still processing", detail="request_pending"
            )
        if status == 429:
            raise ProviderError(
                "rate_limited", f"{self.name} rate limit reached", _retry_after(response)
            )
        if status in (401, 403):
            raise ProviderError("rejected", f"{self.name} rejected the API key")
        if status >= 400:
            error = _error_body(response)
            code = error.get("code") if isinstance(error.get("code"), str) else None
            if status == 400 and code == "json_validate_failed":
                raise _schema_failure(self.name, error.get("failed_generation"))
            if status == 413:
                # Groq: this one request exceeds the per-minute token limit (code
                # rate_limit_exceeded). Waiting cannot help, so the next model takes it at once.
                raise ProviderError(
                    "unavailable", f"{self.name} request is too large", detail="request_too_large"
                )
            raise ProviderError(
                "unavailable",
                f"{self.name} returned HTTP {status}",
                detail=code or f"http_{status}",
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError("malformed", f"{self.name} returned a non-JSON body") from exc


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds until the limit resets: Retry-After, else the longer of Groq's request and
    token reset headers (token limits reset separately from request limits)."""
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        pass
    resets = [
        _duration(response.headers.get(f"x-ratelimit-reset-{kind}", ""))
        for kind in ("requests", "tokens")
    ]
    known = [value for value in resets if value is not None]
    return max(known) if known else None


_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def _duration(text: str) -> float | None:
    """Groq's reset format: "2m59.56s", "7.66s", "120ms"."""
    parts = _DURATION_PART.findall(text.strip())
    if not parts or "".join(n + u for n, u in parts) != text.strip():
        return None
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(number) * scale[unit] for number, unit in parts)


def _error_body(response: httpx.Response) -> dict[str, Any]:
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return {}
    return error if isinstance(error, dict) else {}


def _schema_failure(provider: str, generation: Any) -> ProviderError:
    """Groq's 400 json_validate_failed: the output broke the schema (best-effort mode only).

    ``failed_generation`` is the model's output; an empty one means the model produced no
    answer at all, which is what gpt-oss does when it ends inside its reasoning.
    """
    text = generation.strip() if isinstance(generation, str) else ""
    if not text:
        return ProviderError(
            "malformed", f"{provider} reply was empty", kind="empty", detail="json_validate_failed"
        )
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        return ProviderError(
            "malformed",
            f"{provider} reply is not a JSON object",
            kind="invalid_json",
            detail="json_validate_failed",
        )
    return ProviderError(
        "malformed",
        f"{provider} reply did not match the schema",
        kind="schema_mismatch",
        detail="json_validate_failed",
        generation=value,
    )


def _parse_object(
    text: str | None, provider: str, finish_reason: str | None, output_tokens: int | None
) -> dict[str, Any]:
    if finish_reason in _TRUNCATED:
        raise ProviderError(
            "malformed",
            f"{provider} reply was cut off at the output token limit",
            kind="truncated",
            finish_reason=finish_reason,
            output_tokens=output_tokens,
        )
    if not text or not text.strip():
        raise ProviderError(
            "malformed",
            f"{provider} reply was empty",
            kind="empty",
            finish_reason=finish_reason,
            output_tokens=output_tokens,
        )
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ProviderError(
            "malformed",
            f"{provider} reply is not valid JSON",
            kind="invalid_json",
            finish_reason=finish_reason,
            output_tokens=output_tokens,
        ) from exc
    if not isinstance(value, dict):
        raise ProviderError(
            "malformed", f"{provider} reply is not a JSON object", kind="invalid_json"
        )
    return value


# Groq (OpenAI-compatible) says "length", Gemini "MAX_TOKENS".
_TRUNCATED = frozenset({"length", "MAX_TOKENS"})


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) else None


class _ChatCompletionsProvider(_HttpProvider):
    """OpenAI-compatible /chat/completions with a JSON Schema response format (Groq, NVIDIA).
    Subclasses add their own request options."""

    _strict = False

    def _options(self) -> dict[str, Any]:
        return {}

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        body = {
            "model": self.model,
            "temperature": _TEMPERATURE,
            "messages": [
                {"role": "system", "content": system},
                *({"role": m.role, "content": m.content} for m in messages),
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "architect_reply",
                    "schema": schema,
                    "strict": self._strict,
                },
            },
            **self._options(),
        }
        url = f"{self._base_url}/chat/completions"
        data = self._post(url, {"Authorization": f"Bearer {self._api_key}"}, body)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderError(
                "malformed", f"{self.name} reply has no message", kind="no_content"
            ) from exc
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        finish = choice.get("finish_reason")
        output_tokens = _int(usage.get("completion_tokens"))
        return Completion(
            _parse_object(text, self.name, finish, output_tokens),
            finish,
            _int(usage.get("prompt_tokens")),
            output_tokens,
        )


class GroqProvider(_ChatCompletionsProvider):
    """Best-effort by default (GROQ_STRICT_OUTPUT): Groq still checks the reply against the
    schema and answers 400 json_validate_failed with the output, which _schema_failure hands
    back. The schema is closed, so strict mode also accepts it."""

    name = "groq"

    def __init__(self, *args: Any, strict: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._strict = strict

    def _options(self) -> dict[str, Any]:
        # Reasoning models (gpt-oss) spend part of this budget thinking before they answer.
        return {"max_completion_tokens": self._max_output_tokens}


class RequestBudget:
    """At most ``per_minute`` calls in any 60 s window, shared by every model on one account.
    A call over the limit fails at once as rate_limited, so the chain moves to the next model
    instead of waiting or being refused by the provider."""

    def __init__(self, per_minute: int) -> None:
        self._per_minute = per_minute
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def take(self, provider: str) -> None:
        now = time.monotonic()
        with self._lock:
            while self._calls and now - self._calls[0] >= 60:
                self._calls.popleft()
            if len(self._calls) >= self._per_minute:
                wait = 60 - (now - self._calls[0])
                raise ProviderError(
                    "rate_limited",
                    f"{provider} request limit reached",
                    retry_after=wait,
                    detail="local_request_limit",
                )
            self._calls.append(now)


class NvidiaProvider(_ChatCompletionsProvider):
    """NVIDIA's hosted API: OpenAI-compatible, reasoning returned apart from the answer
    (``reasoning_content``), so ``content`` holds only the JSON."""

    name = "nvidia"

    def __init__(
        self,
        *args: Any,
        reasoning_effort: str = "low",
        budget: RequestBudget | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._reasoning_effort = reasoning_effort
        self._budget = budget

    def _options(self) -> dict[str, Any]:
        # The API streams by default and reasons at "high" unless told otherwise.
        return {
            "max_tokens": self._max_output_tokens,
            "stream": False,
            "reasoning_effort": self._reasoning_effort,
        }

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        if self._budget is not None:
            self._budget.take(self.name)
        return super().complete(system, messages, schema)


class GeminiProvider(_HttpProvider):
    name = "gemini"

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {
                    "role": "model" if m.role == "assistant" else "user",
                    "parts": [{"text": m.content}],
                }
                for m in messages
            ],
            "generationConfig": {
                "temperature": _TEMPERATURE,
                "maxOutputTokens": self._max_output_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        }
        url = f"{self._base_url}/models/{self.model}:generateContent"
        data = self._post(url, {"x-goog-api-key": self._api_key}, body)
        usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        output_tokens = _int(usage.get("candidatesTokenCount"))
        try:
            candidate = data["candidates"][0]
            finish = candidate.get("finishReason")
            parts = (candidate.get("content") or {}).get("parts") or []
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderError(
                "malformed", "gemini reply has no content", kind="no_content"
            ) from exc
        return Completion(
            _parse_object(text, self.name, finish, output_tokens),
            finish,
            _int(usage.get("promptTokenCount")),
            output_tokens,
        )


class FallbackChain:
    """Several models behind the Provider interface, tried in priority order for each call.

    A model that times out, is rate-limited, unreachable or refuses the key is skipped until
    its cooldown passes, then preferred again, so the chain returns to the first model by
    itself. Each call goes to each ready model at most once; when none is ready the call fails
    at once with the time until the first one is. Cooldowns are kept per API process.
    """

    def __init__(self, providers: Sequence[Provider]) -> None:
        self._providers = list(providers)
        self._cooldown_until: dict[int, float] = {}
        self._failed_with: dict[int, ErrorCode] = {}
        self._lock = threading.Lock()
        self._last = self._providers[0]

    @property
    def name(self) -> str:
        return self._last.name

    @property
    def model(self) -> str:
        return self._last.model

    def complete(
        self, system: str, messages: Sequence[ChatMessage], schema: dict[str, Any]
    ) -> Completion:
        with self._lock:
            now = time.monotonic()
            ready = [
                (i, p)
                for i, p in enumerate(self._providers)
                if self._cooldown_until.get(i, 0) <= now
            ]
        if not ready:
            raise self._exhausted("every AI model is cooling down")
        for position, (index, provider) in enumerate(ready):
            started = time.monotonic()
            try:
                reply = provider.complete(system, messages, schema)
            except ProviderError as exc:
                if exc.code not in _COOLDOWN:
                    raise
                # A request too large for this model says nothing about smaller ones.
                too_large = exc.detail == "request_too_large"
                wait = (
                    0.0 if too_large else min(exc.retry_after or _COOLDOWN[exc.code], _MAX_COOLDOWN)
                )
                if wait:
                    with self._lock:
                        self._cooldown_until[index] = time.monotonic() + wait
                        self._failed_with[index] = exc.code
                following = ready[position + 1][1] if position + 1 < len(ready) else None
                log_event(
                    logger,
                    logging.WARNING,
                    "ai.provider_fallback",
                    provider=provider.name,
                    model=provider.model,
                    reason=exc.code,
                    detail=exc.detail,
                    cooldown_s=round(wait),
                    elapsed_ms=round((time.monotonic() - started) * 1000),
                    next_provider=following.name if following else None,
                    next_model=following.model if following else None,
                )
                continue
            with self._lock:
                recovered = self._failed_with.pop(index, None)
                self._cooldown_until.pop(index, None)
            if recovered is not None:
                log_event(
                    logger,
                    logging.INFO,
                    "ai.provider_recovered",
                    provider=provider.name,
                    model=provider.model,
                    after=recovered,
                )
            self._last = provider
            return replace(reply, provider=provider.name, model=provider.model)
        raise self._exhausted("no AI model could answer")

    def _exhausted(self, reason: str) -> ProviderError:
        """Every model failed or is cooling down: retryable, after the soonest cooldown."""
        with self._lock:
            if not self._cooldown_until:  # every model refused this request's size
                return ProviderError("unavailable", reason, detail="all_models_unavailable")
            now = time.monotonic()
            index = min(self._cooldown_until, key=self._cooldown_until.__getitem__)
            wait = max(self._cooldown_until[index] - now, 1.0)
            code = self._failed_with.get(index, "unavailable")
        return ProviderError(code, reason, retry_after=wait, detail="all_models_unavailable")


def build_provider(settings: Settings) -> Provider | None:
    """The configured model plus its fallbacks, or None when the main key is missing.

    Order: AI_PROVIDER's model and its fallback model, then each other provider in
    AI_PROVIDER_ORDER that has a key. Providers without a key are skipped.
    """
    timeout = settings.ai_timeout_seconds
    tokens = settings.ai_max_output_tokens
    groq_key = settings.groq_api_key.get_secret_value() if settings.groq_api_key else None
    gemini_key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else None
    nvidia_key = settings.nvidia_api_key.get_secret_value() if settings.nvidia_api_key else None

    def groq() -> list[Provider]:
        if not groq_key:
            return []
        models = [settings.groq_model, settings.groq_fallback_model.strip()]
        url = settings.groq_base_url
        strict = settings.groq_strict_output
        return [
            GroqProvider(groq_key, m, timeout, url, tokens, strict=strict)
            for m in dict.fromkeys(models)
            if m
        ]

    def gemini() -> list[Provider]:
        if not gemini_key:
            return []
        models = [settings.gemini_model, settings.gemini_fallback_model.strip()]
        url = settings.gemini_base_url
        return [
            GeminiProvider(gemini_key, m, timeout, url, tokens) for m in dict.fromkeys(models) if m
        ]

    def nvidia() -> list[Provider]:
        if not nvidia_key:
            return []
        models = [settings.nvidia_model, settings.nvidia_fallback_model.strip()]
        budget = RequestBudget(settings.nvidia_requests_per_minute)  # one account, all models
        return [
            NvidiaProvider(
                nvidia_key,
                m,
                timeout,
                settings.nvidia_base_url,
                tokens,
                reasoning_effort=settings.nvidia_reasoning_effort,
                budget=budget,
            )
            for m in dict.fromkeys(models)
            if m
        ]

    sources = {"groq": groq, "gemini": gemini, "nvidia": nvidia}
    chain = sources[settings.ai_provider]()
    if not chain:
        return None
    for name in settings.ai_provider_order:
        if name != settings.ai_provider:
            chain += sources[name]()
    return chain[0] if len(chain) == 1 else FallbackChain(chain)
