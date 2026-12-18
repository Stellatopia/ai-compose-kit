# s02.py
import hashlib
import json
import time

from s01 import CONTRACTS, validate_tools

from ai_compose_kit.telemetry import _identifier

SCOPE = ("app", "owner-x")


class ToolInvokeError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _event(event_id, run_id, kind, parent_id, digest, elapsed_ms, status, error):
    return {
        "schema_version": 1,
        "event_id": event_id,
        "run_id": run_id,
        "kind": kind,
        "parent_id": parent_id,
        "definition_digest": digest,
        "elapsed_ms": int(elapsed_ms),
        "status": status,
        "error": error,
        "usage": None,
        "cost": None,
    }


def event_ids(run_id, call_id=None):
    """Check the telemetry contract before any side effects. Keep short legacy IDs."""
    if not _identifier(run_id):
        raise ValueError("run_id")
    if call_id is None and len(run_id) <= 123:
        return run_id + "-root", run_id + "-tool"
    if call_id is not None and (type(call_id) is not str or not call_id.strip()):
        raise ValueError("call_id")
    if call_id is not None:
        # Python allows isolated UTF-16 surrogates. JSON can serialize an invalid
        # pair and a single supplementary scalar identically.
        try:
            call_id.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("call_id") from None
    # Length-safe pair encoding. Never log a caller's raw call ID.
    key = json.dumps([run_id, call_id], ensure_ascii=True, separators=(",", ":"))
    digest = hashlib.sha256(key.encode("ascii")).hexdigest()
    return "root-" + digest, "tool-" + digest


def _record(trace, run_id, ids, digest, started, tool_ms, status, error):
    root = _event(ids[0], run_id, "run", None, digest, (time.monotonic() - started) * 1000, status, error)
    child = _event(ids[1], run_id, "tool", root["event_id"], digest, tool_ms, status, error)
    trace.ingest(root, scope=SCOPE)
    trace.ingest(child, scope=SCOPE)


def authorize_request(client, tool_id, version, args):
    def fail(code):
        raise ToolInvokeError(code)

    if not isinstance(tool_id, str) or tool_id not in CONTRACTS:
        fail("UNKNOWN_TOOL")
    kind, key = CONTRACTS[tool_id]
    if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
        fail("BAD_VERSION")
    if (
        not isinstance(args, dict)
        or set(args) != {key}
        or not isinstance(args[key], str)
        or not args[key].strip()
        or len(args[key]) > 32
    ):
        fail("BAD_ARGS")
    page = client.list_tools(kind)
    items = page.get("items") if isinstance(page, dict) else None
    if (
        not isinstance(items, (list, tuple))
        or sum(isinstance(i, dict) and i.get("id") == tool_id for i in items) != 1
    ):
        fail("UNKNOWN_TOOL")
    current = next(
        (
            i
            for i in (items or [])
            if isinstance(i, dict)
            and i.get("id") == tool_id
            and i.get("type") == kind
            and not isinstance(i.get("version"), bool)
            and isinstance(i.get("version"), int)
        ),
        None,
    )
    if current is None:
        fail("UNKNOWN_TOOL")
    if current["version"] != version:
        fail("BAD_VERSION")
    properties = current.get("attributes")
    limit = properties.get("max_length") if isinstance(properties, dict) else None
    if kind != "lookup":
        try:
            validate_tools([current])
        except (TypeError, ValueError, KeyError):
            fail("BAD_DEFINITION")
        limit = 32
    if type(limit) is not int or not 1 <= limit <= 32 or len(args[key]) > limit:
        fail("BAD_ARGS")
    if client.authorize(tool_id, version) is not True:
        fail("TOOL_DENIED")
    return key


def invoke(client, run_id, tool_id, version, args, lookup, trace, *, call_id=None):
    ids = event_ids(run_id, call_id)
    started = time.monotonic()
    tool_ms = 0.0
    status, error, result = "ok", None, None
    digest = hashlib.sha256((f"{tool_id}:{version}").encode("ascii", "replace")).hexdigest()

    def fail(code):
        raise ToolInvokeError(code)

    try:
        key = authorize_request(client, tool_id, version, args)
        if not callable(lookup):
            fail("LOOKUP_INVALID")
        call_started = time.monotonic()
        result = lookup(args[key])
        tool_ms = (time.monotonic() - call_started) * 1000
    except ToolInvokeError as exc:
        status, error = "failed", exc.code
        _record(trace, run_id, ids, digest, started, tool_ms, status, error)
        raise
    except Exception:
        tool_ms = tool_ms or (time.monotonic() - started) * 1000
        status, error = "failed", "TOOL_ERROR"
        _record(trace, run_id, ids, digest, started, tool_ms, status, error)
        raise
    _record(trace, run_id, ids, digest, started, tool_ms, status, error)
    return result
