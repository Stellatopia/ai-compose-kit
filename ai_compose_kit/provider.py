"""AI-F18 scripted provider adapters: typed completion, usage and error mapping.

Reserve item A02. Two adapters parse scripted wire responses shaped like two
common provider APIs into the same typed result, so equivalent scenarios map to
identical typed values. Usage distinguishes *not reported* (``None``) from a
reported zero. Errors carry a stable code and a retry flag and never carry the
raw body, a header or a credential. Nothing here opens a connection, reads a
credential or calls a provider.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

SCRIPT = Callable[[], tuple[int, object]]
"""A scripted transport returns the HTTP status and the decoded JSON body."""

# Typed error codes.
RATE_LIMITED = "rate_limited"
OVERLOADED = "overloaded"
INVALID_REQUEST = "invalid_request"
AUTHENTICATION = "authentication"
PERMISSION = "permission"
NOT_FOUND = "not_found"
CONTEXT_LENGTH = "context_length"
UNAVAILABLE = "unavailable"
PROVIDER_ERROR = "provider_error"

RETRYABLE = frozenset({RATE_LIMITED, OVERLOADED, UNAVAILABLE})

# Normalized finish reasons.
FINISH_STOP = "stop"
FINISH_LENGTH = "length"
FINISH_TOOL_CALLS = "tool_calls"
FINISH_OTHER = "other"


class TransportFailed(Exception):
    """The scripted transport could not produce a response (timeout, reset)."""


@dataclass(frozen=True)
class Usage:
    """Token usage; ``None`` means the provider did not report a count."""

    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class Completion:
    text: str
    finish: str
    usage: Usage


class ProviderError(Exception):
    """A typed provider failure. The message is only the code; nothing raw is kept."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE

    def public(self) -> dict[str, Any]:
        return {"code": self.code, "retryable": self.retryable}


def _count(value: object) -> int | None:
    # A reported zero is 0; anything absent, null or malformed is "not reported".
    if type(value) is int and value >= 0:
        return value
    return None


def _finish(reason: object) -> str:
    if reason in ("stop", "end_turn", "stop_sequence"):
        return FINISH_STOP
    if reason in ("length", "max_tokens", "max_output_tokens"):
        return FINISH_LENGTH
    if reason in ("tool_calls", "tool_use", "function_call"):
        return FINISH_TOOL_CALLS
    return FINISH_OTHER


class ScriptedAdapter:
    """Base: runs the script and routes the response through ``_parse``/``_error``."""

    name = "scripted"

    def __init__(self, script: SCRIPT) -> None:
        self._script = script

    def complete(self, prompt: str) -> Completion:
        if not isinstance(prompt, str):
            raise ProviderError(INVALID_REQUEST)
        try:
            status, body = self._script()
        except TransportFailed:
            raise ProviderError(UNAVAILABLE) from None
        if status == 200:
            return self._parse(body)
        raise self._error(status, body)

    def _parse(self, body: object) -> Completion:  # pragma: no cover - abstract
        raise ProviderError(PROVIDER_ERROR)

    def _error(self, status: int, body: object) -> ProviderError:
        detail = _error_detail(body)
        kind = str(detail.get("type") or detail.get("code") or "").lower()
        if status == 429 or kind in ("rate_limit_error", "rate_limit_exceeded"):
            return ProviderError(RATE_LIMITED)
        if status in (503, 529) or kind in ("overloaded_error", "overloaded"):
            return ProviderError(OVERLOADED)
        if status == 401 or kind == "authentication_error":
            return ProviderError(AUTHENTICATION)
        if status == 403 or kind == "permission_error":
            return ProviderError(PERMISSION)
        if status == 404 or kind == "not_found_error":
            return ProviderError(NOT_FOUND)
        if "context" in kind and ("length" in kind or "window" in kind):
            return ProviderError(CONTEXT_LENGTH)
        # Some providers mark an over-long prompt only in the message text.
        message = str(detail.get("message") or "").lower()
        if "prompt is too long" in message or "context window" in message:
            return ProviderError(CONTEXT_LENGTH)
        if status == 400 or kind == "invalid_request_error":
            return ProviderError(INVALID_REQUEST)
        if status >= 500:
            return ProviderError(UNAVAILABLE)
        return ProviderError(PROVIDER_ERROR)


def _error_detail(body: object) -> dict[str, Any]:
    if isinstance(body, Mapping) and isinstance(body.get("error"), Mapping):
        return dict(body["error"])
    if isinstance(body, Mapping):
        return dict(body)
    return {}


class ChatCompletionsAdapter(ScriptedAdapter):
    """OpenAI-compatible ``chat.completions`` response shape."""

    name = "chat_completions"

    def _parse(self, body: object) -> Completion:
        try:
            choice = body["choices"][0]  # type: ignore[index]
            text = choice["message"]["content"]
            usage = body.get("usage")  # type: ignore[union-attr]
            if not isinstance(text, str):
                raise TypeError
            counts = usage if isinstance(usage, Mapping) else {}
            reported = Usage(
                input_tokens=_count(counts.get("prompt_tokens")),
                output_tokens=_count(counts.get("completion_tokens")),
            )
        except (TypeError, KeyError, IndexError, AttributeError):
            raise ProviderError(PROVIDER_ERROR) from None
        return Completion(text=text, finish=_finish(choice.get("finish_reason")), usage=reported)


class MessagesAdapter(ScriptedAdapter):
    """Anthropic-compatible ``messages`` response shape."""

    name = "messages"

    def _parse(self, body: object) -> Completion:
        try:
            blocks = body["content"]  # type: ignore[index]
            if not isinstance(blocks, list):
                raise TypeError
            text = "".join(
                block["text"]
                for block in blocks
                if isinstance(block, Mapping) and block.get("type") == "text"
            )
            usage = body.get("usage")  # type: ignore[union-attr]
            counts = usage if isinstance(usage, Mapping) else {}
            reported = Usage(
                input_tokens=_count(counts.get("input_tokens")),
                output_tokens=_count(counts.get("output_tokens")),
            )
        except (TypeError, KeyError, IndexError, AttributeError):
            raise ProviderError(PROVIDER_ERROR) from None
        return Completion(text=text, finish=_finish(body.get("stop_reason")), usage=reported)  # type: ignore[union-attr]
