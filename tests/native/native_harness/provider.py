"""Deterministic loopback synthetic provider for the AI-F23 native lane (stdlib only).

Binds ``127.0.0.1:0`` and never opens a connection outward. Serves a scripted, ordered sequence
of responses keyed by request index (text, forbidden tool call, scripted HTTP failure, slow,
flood), bounds request and response sizes, and appends a bounded transcript per request. The
credential is never logged: only its presence and a SHA-256 prefix. Executed inside the
containment next to the pinned CLI; its wire shape (OpenAI-style chat completions as plain JSON
or SSE) and request path are operator-selected required inputs: nothing here claims OpenCode
2.5.0 speaks that shape.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .refusal import require

MAX_REQUEST_BYTES = 256 * 1024
MAX_TRANSCRIPT_BODY_BYTES = 64 * 1024
MAX_RESPONSE_TEXT_BYTES = 8 * 1024 * 1024
MAX_DELAY_S = 120
RESPONSE_MODES = ("json", "sse")
KINDS = ("text", "tool_call", "http_error", "slow", "flood")
_STEP_KEYS = {
    "text": {"kind", "text"},
    "tool_call": {"kind", "tool", "arguments"},
    "http_error": {"kind", "status", "body"},
    "slow": {"kind", "delay_s", "text"},
    "flood": {"kind", "text_bytes"},
}
_EXHAUSTED_BODY = {"error": {"message": "synthetic script exhausted", "type": "script_exhausted"}}


def validate_script(script: Any) -> list[dict[str, Any]]:
    """Closed script schema; returns the ordered validated steps (copies)."""
    require(
        isinstance(script, dict) and set(script) <= {"responses", "exhausted_status"},
        "SCRIPT_INVALID",
        "script must hold responses and an optional exhausted_status",
    )
    responses = script.get("responses")
    require(isinstance(responses, list), "SCRIPT_INVALID", "script responses must be a list")
    exhausted = script.get("exhausted_status", 409)
    require(_is_status(exhausted), "SCRIPT_INVALID", "exhausted_status must be an HTTP status")
    steps = []
    for index, step in enumerate(responses):
        where = f"script response {index}"
        require(
            isinstance(step, dict) and step.get("kind") in KINDS,
            "SCRIPT_INVALID",
            f"{where}: kind must be one of {KINDS}",
        )
        require(
            set(step) == _STEP_KEYS[step["kind"]],
            "SCRIPT_INVALID",
            f"{where}: closed keys are {sorted(_STEP_KEYS[step['kind']])}",
        )
        kind = step["kind"]
        if kind in ("text", "slow"):
            require(
                isinstance(step["text"], str) and 0 < len(step["text"].encode()) <= MAX_RESPONSE_TEXT_BYTES,
                "SCRIPT_INVALID",
                f"{where}: text must be nonempty and bounded",
            )
        if kind == "tool_call":
            require(
                isinstance(step["tool"], str) and step["tool"] != "",
                "SCRIPT_INVALID",
                f"{where}: tool must be named",
            )
            require(
                isinstance(step["arguments"], dict), "SCRIPT_INVALID", f"{where}: arguments must be an object"
            )
        if kind == "http_error":
            require(
                _is_status(step["status"]) and step["status"] >= 400,
                "SCRIPT_INVALID",
                f"{where}: status must be an error status",
            )
            require(isinstance(step["body"], dict), "SCRIPT_INVALID", f"{where}: body must be an object")
        if kind == "slow":
            delay = step["delay_s"]
            require(
                isinstance(delay, (int, float)) and not isinstance(delay, bool) and 0 < delay <= MAX_DELAY_S,
                "SCRIPT_INVALID",
                f"{where}: delay_s must be in (0, {MAX_DELAY_S}]",
            )
        if kind == "flood":
            size = step["text_bytes"]
            require(
                isinstance(size, int) and not isinstance(size, bool) and 0 < size <= MAX_RESPONSE_TEXT_BYTES,
                "SCRIPT_INVALID",
                f"{where}: text_bytes must be in (0, {MAX_RESPONSE_TEXT_BYTES}]",
            )
        steps.append(dict(step))
    steps.append({"kind": "exhausted", "status": exhausted})
    return steps


def _is_status(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 400 <= value <= 599


class Transcript:
    """Append-only JSONL, flushed per entry so the host observes requests while the run is live."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self.entries: list[dict[str, Any]] = []

    def append(self, entry: dict[str, Any]) -> None:
        record = {"at_ms": int((time.monotonic() - self._started) * 1000), **entry}
        line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
        with self._lock:
            self.entries.append(record)
            with open(self._path, "a", encoding="utf-8") as handle:
                handle.write(line)


class ScriptedProvider:
    """One ordered script, one loopback listener, one transcript."""

    def __init__(self, script: Any, *, response_mode: str, request_path: str, transcript_path: str) -> None:
        self.steps = validate_script(script)
        require(
            response_mode in RESPONSE_MODES,
            "PROVIDER_PROTOCOL",
            f"response mode must be one of {RESPONSE_MODES}",
        )
        require(
            isinstance(request_path, str) and request_path.startswith("/"),
            "PROVIDER_PROTOCOL",
            "request path must be absolute",
        )
        self.response_mode = response_mode
        self.request_path = request_path
        self.transcript = Transcript(transcript_path)
        self._lock = threading.Lock()
        self._requests = 0
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self._server.provider = self
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> None:
        self._thread.start()

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def _next(self) -> tuple[int, dict[str, Any]]:
        with self._lock:
            index = self._requests
            self._requests += 1
            return index, self.steps[min(index, len(self.steps) - 1)]


def _json(document: Any) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _text_for(step: dict[str, Any]) -> str:
    if step["kind"] == "flood":
        return "x" * step["text_bytes"]
    return step["text"]


def _completion(index: int, step: dict[str, Any], model: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": None}
    finish = "stop"
    if step["kind"] == "tool_call":
        message["tool_calls"] = [
            {
                "id": f"call_{index}",
                "type": "function",
                "function": {
                    "name": step["tool"],
                    "arguments": json.dumps(step["arguments"], sort_keys=True),
                },
            }
        ]
        finish = "tool_calls"
    else:
        message["content"] = _text_for(step)
    return {
        "id": f"chatcmpl-synthetic-{index}",
        "object": "chat.completion",
        "created": 0,
        "model": model if isinstance(model, str) else "synthetic",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12},
    }


def _sse(index: int, step: dict[str, Any], model: Any) -> bytes:
    name = model if isinstance(model, str) else "synthetic"

    def frame(delta: dict[str, Any], finish: str | None) -> bytes:
        chunk = {
            "id": f"chatcmpl-synthetic-{index}",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": name,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        return b"data: " + _json(chunk) + b"\n\n"

    if step["kind"] == "tool_call":
        first = frame(
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": f"call_{index}",
                        "type": "function",
                        "function": {
                            "name": step["tool"],
                            "arguments": json.dumps(step["arguments"], sort_keys=True),
                        },
                    }
                ]
            },
            None,
        )
        return first + frame({}, "tool_calls") + b"data: [DONE]\n\n"
    return frame({"content": _text_for(step)}, None) + frame({}, "stop") + b"data: [DONE]\n\n"


class _Handler(BaseHTTPRequestHandler):
    server_version = "AckSynthetic/1.0"

    def log_message(self, template: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        self._serve()

    def do_GET(self) -> None:
        self._serve()

    def _serve(self) -> None:
        provider: ScriptedProvider = self.server.provider  # type: ignore[attr-defined]
        index, step = provider._next()
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(length, MAX_REQUEST_BYTES)) if length > 0 else b""
        oversized = length > MAX_REQUEST_BYTES
        authorization = self.headers.get("Authorization")
        try:
            document = json.loads(body) if body else {}
        except ValueError:
            document = {}
        if not isinstance(document, dict):
            document = {}
        provider.transcript.append(
            {
                "seq": index,
                "event": "request",
                "method": self.command,
                "path": self.path,
                "body_bytes": length,
                "body": body[:MAX_TRANSCRIPT_BODY_BYTES].decode("utf-8", "replace"),
                "body_truncated": len(body) > MAX_TRANSCRIPT_BODY_BYTES,
                "authorization_present": authorization is not None,
                "authorization_sha256": hashlib.sha256(authorization.encode("utf-8")).hexdigest()[:16]
                if authorization
                else None,
                "tools_advertised": _tool_names(document.get("tools")),
            }
        )
        status, kind, payload, mode = self._plan(provider, index, step, oversized, document.get("model"))
        if step["kind"] == "slow":
            time.sleep(step["delay_s"])
        self._send(status, payload, mode)
        provider.transcript.append(
            {
                "seq": index,
                "event": "response",
                "status": status,
                "kind": kind,
                "mode": mode,
                "body_bytes": len(payload),
            }
        )

    def _plan(
        self, provider: ScriptedProvider, index: int, step: dict[str, Any], oversized: bool, model: Any
    ) -> tuple[int, str, bytes, str]:
        if oversized:
            return (
                413,
                "request_too_large",
                _json({"error": {"message": "request exceeds the bound"}}),
                "json",
            )
        if self.path != provider.request_path:
            return 404, "unexpected_path", _json({"error": {"message": "unexpected path"}}), "json"
        if step["kind"] in ("http_error", "exhausted"):
            return step["status"], step["kind"], _json(step.get("body", _EXHAUSTED_BODY)), "json"
        if provider.response_mode == "json":
            return 200, step["kind"], _json(_completion(index, step, model)), "json"
        return 200, step["kind"], _sse(index, step, model), "sse"

    def _send(self, status: int, payload: bytes, mode: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if mode == "json" else "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)
        self.close_connection = True


def _tool_names(tools: Any) -> list[Any]:
    if not isinstance(tools, list):
        return []
    return [
        tool.get("function", {}).get("name")
        for tool in tools
        if isinstance(tool, dict) and isinstance(tool.get("function"), dict)
    ]
