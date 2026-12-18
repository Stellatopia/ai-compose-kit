"""AI-F48 Observability: scoped in-memory trace store.

An in-memory, scope-bound store of closed, versioned run/model/tool events with explicit
known-or-unknown usage and cost, idempotent identical replay, rejected conflicts and
foreign events, authorized query/summary and a deterministic canonical export. Native
capture integration and any backend follow the Runtime and Tool packages. See
``specs/observability/spec.md`` (O-01..O-06).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from .errors import DefinitionError

EVENT_FIELDS = frozenset(
    {
        "schema_version",
        "event_id",
        "run_id",
        "kind",
        "parent_id",
        "definition_digest",
        "elapsed_ms",
        "status",
        "error",
        "usage",
        "cost",
    }
)
KINDS = ("run", "model", "tool")
CHILD_KINDS = ("model", "tool")
STATUSES = ("ok", "failed", "cancelled", "timed_out")
USAGE_FIELDS = frozenset({"input_tokens", "output_tokens", "source"})
COST_FIELDS = frozenset({"amount", "currency", "source"})
INGESTED = frozenset({"inserted", "unchanged"})
Scope = tuple[str, str]  # (application, owner): a trusted caller-supplied tuple

SCHEMA_VERSION = 1
_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_AMOUNT = re.compile(r"^\d+(?:\.\d+)?$")  # a nonnegative decimal string; never a float


def _nonblank_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


# Trace producers map their source to a stable category rather than forwarding
# response text. Identifiers are caller-generated correlation tokens, never labels.
_SOURCES = ("native", "provider", "unavailable")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_CREDENTIAL = re.compile(
    r"(?:^|[-_])(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|bearer|(?:AKIA|ASIA)[0-9A-Z]{16})", re.IGNORECASE
)


def _identifier(value: object) -> bool:
    return type(value) is str and _ID.fullmatch(value) is not None and not _CREDENTIAL.search(value)


def _source(value: object) -> bool:
    return type(value) is str and value in _SOURCES


def _count(value: object) -> bool:
    """A known count: a strict nonnegative integer. ``None`` is unknown; ``bool`` and floats are not counts."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _valid_usage(usage: object) -> bool:
    if usage is None:
        return True
    if not isinstance(usage, Mapping) or set(usage) != USAGE_FIELDS or not _source(usage["source"]):
        return False
    return all(usage[key] is None or _count(usage[key]) for key in ("input_tokens", "output_tokens"))


def _valid_cost(cost: object) -> bool:
    if cost is None:
        return True
    if not isinstance(cost, Mapping) or set(cost) != COST_FIELDS:
        return False
    return (
        isinstance(cost["amount"], str)
        and _AMOUNT.fullmatch(cost["amount"]) is not None
        and isinstance(cost["currency"], str)
        and _CURRENCY.fullmatch(cost["currency"]) is not None
        and _source(cost["source"])
    )


def _valid_event(event: object) -> bool:
    """Closed-event shape (O-02). Correlation (O-03) needs the store and is checked at ingest."""
    if not isinstance(event, Mapping) or set(event) != EVENT_FIELDS:
        return False
    version = event["schema_version"]
    if not _count(version) or version != SCHEMA_VERSION:  # strict integer 1; True is not 1
        return False
    if not _identifier(event["event_id"]) or not _identifier(event["run_id"]):
        return False
    if event["parent_id"] is not None and not _identifier(event["parent_id"]):
        return False
    if event["kind"] not in KINDS or event["status"] not in STATUSES:
        return False
    digest = event["definition_digest"]
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        return False
    if not _count(event["elapsed_ms"]):
        return False
    error = event["error"]
    if not (
        error is None
        or (type(error) is str and _ERROR_CODE.fullmatch(error) and not _CREDENTIAL.search(error))
    ):
        return False
    return _valid_usage(event["usage"]) and _valid_cost(event["cost"])


def _valid_scope(scope: object) -> bool:
    return isinstance(scope, tuple) and len(scope) == 2 and all(_nonblank_str(part) for part in scope)


def _canonical(event: Mapping[str, Any]) -> str:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def _snapshot(event: Mapping[str, Any]) -> dict[str, Any]:
    """O-02 has exactly two nested records. Copy their scalar fields as plain dictionaries."""
    result = dict(event)
    for name in ("usage", "cost"):
        if isinstance(result.get(name), Mapping):
            result[name] = dict(result[name])
    return result


class _Run:
    __slots__ = ("definition_digest", "root_id")

    def __init__(self, root_id: str, definition_digest: str) -> None:
        self.root_id = root_id
        self.definition_digest = definition_digest


class TraceStore:
    """In-memory trace store bound to one trusted ``(application, owner)`` scope."""

    def __init__(self, scope: Scope) -> None:
        if not _valid_scope(scope):
            raise DefinitionError("INVALID_INPUT", "scope must be (application, owner)")
        self._scope = scope
        self._events: dict[str, dict[str, Any]] = {}  # event id -> stored event, in ingest order
        self._runs: dict[str, _Run] = {}  # run id -> its single root

    def _authorized(self, scope: Scope) -> None:
        if scope != self._scope:
            raise DefinitionError("UNAUTHORIZED")

    def ingest(self, event: Mapping[str, Any], *, scope: Scope) -> str:
        self._authorized(scope)
        if not isinstance(event, Mapping):
            raise DefinitionError("INVALID_INPUT", "malformed trace event")
        stored = _snapshot(event)
        if not _valid_event(stored):
            raise DefinitionError("INVALID_INPUT", "malformed trace event")
        event_id, run_id, kind = stored["event_id"], stored["run_id"], stored["kind"]
        if event_id in self._events:
            if self._events[event_id] != stored:
                raise DefinitionError("INVALID_INPUT", "event id already stored with different content")
            return "unchanged"
        parent_id = stored["parent_id"]
        run = self._runs.get(run_id)
        if kind == "run":
            if parent_id is not None or run is not None:
                raise DefinitionError("INVALID_INPUT", "a run has exactly one root without a parent")
        else:
            if (
                run is None
                or parent_id != run.root_id
                or stored["definition_digest"] != run.definition_digest
            ):
                raise DefinitionError("INVALID_INPUT", "child event does not match the run's root")
        self._events[event_id] = stored
        if kind == "run":
            self._runs[run_id] = _Run(event_id, stored["definition_digest"])
        return "inserted"

    def _owned_run(self, run_id: str, scope: Scope) -> _Run:
        self._authorized(scope)
        run = self._runs.get(run_id)
        if run is None:  # unknown and foreign are one refusal: nothing is disclosed
            raise DefinitionError("UNAUTHORIZED")
        return run

    def query(self, run_id: str, *, scope: Scope) -> list[dict[str, Any]]:
        self._owned_run(run_id, scope)
        return [_snapshot(event) for event in self._events.values() if event["run_id"] == run_id]

    def summarize(self, run_id: str, *, scope: Scope) -> dict[str, Any]:
        run = self._owned_run(run_id, scope)
        events = [event for event in self._events.values() if event["run_id"] == run_id]
        model_events = [event for event in events if event["kind"] == "model"]

        def total(field: str) -> int | None:
            # Known only when every model event reports a known integer; never a coerced zero.
            values = [event["usage"][field] if event["usage"] is not None else None for event in model_events]
            if not model_events or any(value is None for value in values):
                return None
            return sum(values)

        costs = [event["cost"] for event in events if event["cost"] is not None]
        return {
            "run_id": run_id,
            "model_calls": len(model_events),
            "tool_calls": sum(event["kind"] == "tool" for event in events),
            "elapsed_ms": self._events[run.root_id]["elapsed_ms"],
            "input_tokens": total("input_tokens"),
            "output_tokens": total("output_tokens"),
            "cost": dict(costs[0]) if len(costs) == 1 else None,
        }

    def export(self) -> str:
        return "".join(_canonical(event) for event in self._events.values())
