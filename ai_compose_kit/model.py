"""Single-turn chat completion with a shared deadline across attempts."""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import shlex
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from itertools import islice
from typing import Protocol
from urllib.parse import urlsplit

from .credential import read_key

MODEL_INPUT_LIMIT_CHARS = 200_000
_RESPONSE_LIMIT = 8 * 1024 * 1024


@dataclass(frozen=True)
class ModelRequest:
    system: str
    prompt: str
    model: str
    max_output_tokens: int
    variant: str = ""
    label: str = ""


@dataclass(frozen=True)
class ModelSettings:
    base_url: str
    token_command: tuple[str, ...]
    provider_id: str
    output_limit: int
    timeout_s: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ModelSettings:
        source = os.environ if env is None else env

        def required(name: str) -> str:
            value = source.get(name, "")
            if not value.strip():
                raise ModelError("runtime-unavailable", f"Invalid {name}")
            return value

        def number(name: str, default: int, maximum: int) -> int:
            try:
                value = int(source.get(name, str(default)))
                if 1 <= value <= maximum:
                    return value
            except ValueError:
                pass
            raise ModelError("runtime-unavailable", f"Invalid {name}")

        base_url = required("AICOMPOSEKIT_LLM_BASE_URL")
        try:
            url = urlsplit(base_url)
            if (
                not base_url.startswith(("http://", "https://"))
                or not url.hostname
                or url.username is not None
                or "?" in base_url
                or "#" in base_url
                or any(c.isspace() or ord(c) < 32 for c in base_url)
                or url.port == 0
            ):
                raise ValueError
        except ValueError:
            raise ModelError("runtime-unavailable", "Invalid AICOMPOSEKIT_LLM_BASE_URL") from None
        try:
            command = tuple(shlex.split(required("AICOMPOSEKIT_TOKEN_COMMAND")))
            if not command or not command[0]:
                raise ValueError
        except ValueError:
            raise ModelError("runtime-unavailable", "Invalid AICOMPOSEKIT_TOKEN_COMMAND") from None
        return cls(
            base_url,
            command,
            required("AICOMPOSEKIT_LLM_PROVIDER_ID"),
            number("AICOMPOSEKIT_MODEL_OUTPUT_LIMIT", 16000, 32000),
            number("AICOMPOSEKIT_MODEL_TIMEOUT_S", 900, 3600),
        )


@dataclass(frozen=True)
class AttemptLog:
    n: int
    result: str
    status: int | None
    provider_code: str | None
    elapsed_ms: int


@dataclass(frozen=True)
class ModelResponse:
    text: str
    finish_reason: str
    model: str | None
    usage: dict | None
    reasoning_chars: int
    elapsed_ms: int
    attempt_log: tuple[AttemptLog, ...]
    attempts: int
    model_sent: str


class ModelError(Exception):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        attempts: int = 0,
        attempt_log: tuple[AttemptLog, ...] = (),
        usage: dict | None = None,
        finish_reason: str | None = None,
        model: str | None = None,
        reasoning_chars: int = 0,
        elapsed_ms: int = 0,
    ):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.attempts = attempts
        self.attempt_log = attempt_log
        self.usage = usage
        self.finish_reason = finish_reason
        self.model = model
        self.reasoning_chars = reasoning_chars
        self.elapsed_ms = elapsed_ms


class Model(Protocol):
    def complete(self, request: ModelRequest) -> ModelResponse: ...


def _elapsed(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _timeout() -> ModelError:
    return ModelError("runtime-timeout", "Model call deadline exceeded")


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _usage(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    return {
        "input_tokens": value.get("prompt_tokens"),
        "output_tokens": value.get("completion_tokens"),
        "reasoning_tokens": _object(value.get("completion_tokens_details")).get("reasoning_tokens"),
        "cached_tokens": _object(value.get("prompt_tokens_details")).get("cached_tokens"),
        "source": "provider",
    }


def _text(message: dict) -> tuple[str, int]:
    reasoning = message.get("reasoning_content")
    if not isinstance(reasoning, str) or not reasoning.strip():
        reasoning = message.get("reasoning")
    if isinstance(reasoning, str) and reasoning.strip():
        reasoning.encode("utf-8")
        count = len(reasoning)
    else:
        count = 0
    content = message.get("content")
    text = content.lstrip() if isinstance(content, str) else ""
    if text.startswith("<think>"):
        prefix, end, text = text.partition("</think>")
        if not end:
            return "", len(prefix)
        count = count or len(prefix) + len(end)
    return text.lstrip(), count


class _Attempt:
    """Own the connection and its deadline, including close-delimited responses."""

    def __init__(self, deadline: float, keys: list[str], request: ModelRequest):
        self.deadline = deadline
        self.key = keys[-1]
        self.keys = keys
        inputs = (request.system, request.prompt)
        protected = set(keys)
        for value in inputs:
            if value.strip():
                protected.update((value, value.strip()))
        self.protected = sorted(protected, key=len, reverse=True)
        self.status = None
        self.provider_code = None
        self.expired = False

    def send(self, base_url: str, body: bytes) -> tuple[str, dict]:
        url = urlsplit(base_url)
        connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise _timeout()
        conn = connection(url.hostname, url.port, timeout=remaining)
        sock = None

        def expire():
            self.expired = True
            active = sock or conn.sock
            if active is not None:
                try:
                    active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        timer = threading.Timer(remaining, expire)
        raw = b""
        timer.start()
        try:
            conn.connect()
            # getresponse may detach the socket when the server sends Connection: close.
            sock = conn.sock
            if self.expired or time.monotonic() >= self.deadline:
                raise _timeout()
            conn.request(
                "POST",
                url.path.rstrip("/") + "/chat/completions",
                body,
                {
                    "Authorization": f"Bearer {self.key}",
                    "Content-Type": "application/json",
                },
            )
            with conn.getresponse() as response:
                self.status = response.status
                raw = response.read(_RESPONSE_LIMIT + 1)
                if self.expired or time.monotonic() >= self.deadline:
                    raise _timeout()
                if len(raw) > _RESPONSE_LIMIT:
                    reason = "Response exceeds 8 MiB"
                    if response.length is not None:
                        reason += f" (Content-Length: {len(raw) + response.length})"
                    raise ModelError("runtime-output-limit", self.detail(raw, reason, interrupted=True))
                if response.length:
                    raise http.client.IncompleteRead(raw, response.length)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if self.expired or isinstance(exc, TimeoutError) or time.monotonic() >= self.deadline:
                raise _timeout() from None
            if isinstance(exc, (OSError, http.client.IncompleteRead)):
                partial = exc.partial if isinstance(exc, http.client.IncompleteRead) else raw
                return self.parse(partial, interrupted=True)
            raise ModelError("runtime-failed", "Invalid HTTP response") from None
        finally:
            timer.cancel()
            conn.close()
            timer.join()
        return self.parse(raw)

    def _matches(self, value: str) -> Iterator[tuple[int, int]]:
        # Search only the original text. Equal offsets favor the longest protected value.
        matches = [(value.find(secret), secret) for secret in self.protected]
        cursor = 0
        while True:
            next_match = min(
                (item for item in matches if item[0] >= 0), key=lambda item: item[0], default=None
            )
            if next_match is None:
                return
            start, secret = next_match
            cursor = start + len(secret)
            yield start, cursor
            matches = [
                (value.find(secret, cursor) if 0 <= pos < cursor else pos, secret) for pos, secret in matches
            ]

    def redact(self, value: str) -> str:
        return self._render(value, self._matches(value))

    @staticmethod
    def _render(value: str, spans: Iterator[tuple[int, int]]) -> str:
        parts = []
        cursor = 0
        for start, end in spans:
            if start >= cursor:
                parts.extend((value[cursor:start], "[redacted]"))
            cursor = max(cursor, end)
        return "".join(parts) + value[cursor:]

    def _escaped_spans(self, source: str, offset: int) -> Iterator[tuple[int, int]]:
        try:
            decoded = json.loads('"' + source + '"')
        except ValueError:
            yield offset, offset + len(source)
            return

        # Map decoded matches back to the original spelling without rewriting safe text.
        matches = list(islice(self._matches(decoded), 300))
        if not matches:
            return
        units = re.finditer(
            r"\\u[dD][89aAbB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}|"
            r"\\u[0-9a-fA-F]{4}|\\.|[^\\]",
            source,
        )
        index = 0
        for start, end in matches:
            first = next(islice(units, start - index, None))
            last = next(islice(units, end - start - 2, None)) if end > start + 1 else first
            yield offset + first.start(), offset + last.end()
            index = end

    def detail(self, raw: bytes, reason: str, *, interrupted: bool) -> str:
        excerpt = raw.decode("utf-8", errors="replace")
        if interrupted:
            # A shorter complete match must not hide a longer truncated value.
            cut = len(excerpt)
            for secret in self.protected:
                if excerpt.endswith(secret):
                    continue
                start = max(0, len(excerpt) - len(secret) + 1)
                while (start := excerpt.find(secret[0], start, cut)) != -1:
                    if secret.startswith(excerpt[start:]):
                        cut = start
                        break
                    start += 1
            excerpt = excerpt[:cut]

        # Every match emits a marker, so later matches cannot affect the first 300 characters.
        spans = list(islice(self._matches(excerpt), 300))
        if excerpt.lstrip().startswith(("{", "[", '"')):
            strings = r'"(?:[^"\\]++|\\.)*+("|\\?\Z)'
            for match in re.finditer(strings, excerpt, flags=re.DOTALL):
                token = match.group()
                if match.group(1) != '"':
                    spans.append(match.span())
                elif "\\" in token:
                    spans.extend(self._escaped_spans(token[1:-1], match.start() + 1))
        elif "\\" in excerpt:
            spans.extend(self._escaped_spans(excerpt, 0))

        excerpt = self._render(excerpt, iter(sorted(spans)))[:300]
        return f"HTTP {self.status} {reason}: {excerpt}"

    def parse(self, raw: bytes, *, interrupted: bool = False) -> tuple[str, dict]:
        invalid = False

        def number(value: str) -> float | None:
            nonlocal invalid
            parsed = float(value)
            if not math.isfinite(parsed):
                invalid = True
                return None
            return parsed

        def safe_string(value: object) -> str | None:
            nonlocal invalid
            if not isinstance(value, str):
                return None
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                invalid = True
                return None
            return self.redact(value)

        try:
            data = _object(json.loads(raw.decode("utf-8"), parse_constant=number, parse_float=number))
        except (ValueError, RecursionError):
            data = {}
        code = _object(data.get("error")).get("code")
        if type(code) in (str, int):
            self.provider_code = safe_string(str(code))
        if interrupted and not (self.status is not None and 300 <= self.status < 500 and self.status != 429):
            raise ModelError("runtime-unavailable", "Connection failed or interrupted") from None
        choices = data.get("choices")
        choice = _object(choices[0]) if isinstance(choices, list) and choices else {}
        finish = choice.get("finish_reason")
        try:
            text, count = _text(_object(choice.get("message")))
        except UnicodeEncodeError:
            invalid = True
            text, count = "", 0
        text = safe_string(text)
        usage = _usage(data.get("usage"))
        if usage is not None:
            for field, value in usage.items():
                if field != "source" and value is not None and type(value) is not int:
                    invalid = True
                    usage[field] = None
                elif type(value) is int and str(value) in self.keys:
                    usage[field] = None
        metadata = {
            "finish_reason": safe_string(finish),
            "model": safe_string(data.get("model")),
            "usage": usage,
            "reasoning_chars": count,
        }
        if finish == "model_context_window_exceeded" or (self.status == 400 and str(code) == "1261"):
            error = "model-input-too-large"
        elif self.status == 429 or 500 <= self.status < 600:
            error = "runtime-unavailable"
        elif 300 <= self.status < 500:
            error = "runtime-rejected"
        elif invalid or not 200 <= self.status < 300 or finish != "stop" or not text:
            error = "runtime-failed"
        else:
            return text, metadata
        reason = error
        if self.provider_code:
            reason += f" provider_code={self.provider_code}"
        if finish == "length":
            reason += " finish_reason=length"
        raise ModelError(error, self.detail(raw, reason, interrupted=interrupted), **metadata)


class HttpModel:
    def __init__(self, settings: ModelSettings, *, sleep: Callable[[float], None] = time.sleep):
        self.settings = settings
        self.sleep = sleep

    def complete(self, request: ModelRequest) -> ModelResponse:
        if request.variant not in ("", "low", "high", "max"):
            raise ValueError("Invalid variant")
        if type(request.max_output_tokens) is not int or request.max_output_tokens <= 0:
            raise ValueError("Expected positive max_output_tokens")
        if len(request.system) + len(request.prompt) > MODEL_INPUT_LIMIT_CHARS:
            raise ModelError("model-input-too-large", "Input exceeds 200000 characters")
        payload = {
            "model": request.model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
            "max_tokens": min(request.max_output_tokens, self.settings.output_limit),
            "temperature": 0.1,
        }
        if request.variant:
            payload["reasoning_effort"] = request.variant
        body = json.dumps(payload, ensure_ascii=False).encode()
        start = time.monotonic()
        deadline = start + self.settings.timeout_s
        logs = []
        keys = []
        try:
            for n, delay in enumerate((0, 2, 4), 1):
                if deadline - time.monotonic() <= delay:
                    raise _timeout()
                if delay:
                    self.sleep(delay)
                if time.monotonic() >= deadline:
                    raise _timeout()
                attempt_start = time.monotonic()
                try:
                    key = read_key(self.settings.token_command)
                except ModelError:
                    if time.monotonic() >= deadline:
                        raise _timeout() from None
                    raise
                if time.monotonic() >= deadline:
                    raise _timeout()
                keys.append(key)
                attempt = _Attempt(deadline, keys, request)
                try:
                    text, metadata = attempt.send(self.settings.base_url, body)
                except ModelError as error:
                    logs.append(
                        AttemptLog(
                            n, error.code, attempt.status, attempt.provider_code, _elapsed(attempt_start)
                        )
                    )
                    if error.code != "runtime-unavailable" or n == 3:
                        raise
                    continue
                logs.append(
                    AttemptLog(n, "ok", attempt.status, attempt.provider_code, _elapsed(attempt_start))
                )
                return ModelResponse(
                    text=text,
                    elapsed_ms=_elapsed(start),
                    attempt_log=tuple(logs),
                    attempts=n,
                    model_sent=request.model,
                    **metadata,
                )
        except ModelError as error:
            error.attempts = len(logs)
            error.attempt_log = tuple(logs)
            error.elapsed_ms = _elapsed(start)
            raise
