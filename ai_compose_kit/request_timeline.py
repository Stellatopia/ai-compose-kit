"""Local per-request diagnostics. Host supplies ordered monotonic offsets, never payloads."""

from copy import deepcopy
from uuid import uuid4

from .observation_rules import allowed_step, valid_outcome


def _time(value, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError("invalid offset")


def _unattributed(left, right, intervals):
    cursor, gap = left, 0
    for start, end in sorted(intervals):
        if start >= right:
            break
        gap += max(0, start - cursor)
        cursor = max(cursor, end)
    return gap + max(0, right - cursor)


class Timeline:
    """One host-owned, single-writer timeline. Never use diagnostics to authorize execution."""

    def __init__(self, *, max_attempts=2):
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("invalid attempt budget")
        self._max_attempts = max_attempts
        self.run_id = uuid4().hex
        self._models = []
        self._events = []
        self._calls = {}
        self._intervals = []
        self._last = 0

    def model(self, start, end, *, first=None, cancelled=False):
        _time(start, self._last)
        _time(end, start)
        if first is not None:
            _time(first, start)
            _time(end, first)
        if type(cancelled) is not bool:
            raise ValueError("invalid cancellation")
        if self._models and self._models[-1]["cancelled"]:
            raise ValueError("request cancelled")
        # A new model step invalidates pending decisions. In-flight tools
        # can still report their actual outcome against the original step.
        for call_id, prev in list(self._calls.items()):
            if prev["state"] in ("requested", "validated", "authorized", "retry_wait", "busy"):
                reason = "cancelled" if cancelled else "superseded"
                self._record(call_id, reason, start, prev["attempt"], prev)
        self._models.append(
            {
                "model_step": len(self._models) + 1,
                "start": start,
                "end": end,
                "first_ms": None if first is None else first - start,
                "cancelled": cancelled,
            }
        )
        self._last = end

    def step(self, call_id, state, at):
        _time(at, self._last)
        if type(call_id) is not int or call_id < 1 or type(state) is not str:
            raise ValueError("invalid step")
        prev = self._calls.get(call_id)
        if prev is None:
            if state != "requested" or not self._models or self._models[-1]["cancelled"]:
                raise ValueError("invalid request")
            attempt = 0
        else:
            if prev["state"] != "executing" and prev["model_step"] != len(self._models):
                raise ValueError("stale model step")
            if state == "retry_wait" and prev["attempt"] >= self._max_attempts:
                raise ValueError("attempt budget exhausted")
            if not allowed_step(prev["state"], state):
                raise ValueError("invalid transition")
            attempt = prev["attempt"] + int(state == "executing")
        self._record(call_id, state, at, attempt, prev)

    def _record(self, call_id, state, at, attempt, prev):
        parent = prev["model_step"] if prev else len(self._models)
        event = {"model_step": parent, "call_id": call_id, "state": state, "at": at, "attempt": attempt}
        if state in ("ok", "unknown", "busy", "failed", "denied", "rejected"):
            executed = prev["state"] == "executing"
            if not valid_outcome(state, executed, state == "busy"):
                raise ValueError("inconsistent outcome")
            event.update(executed=executed)
        if prev is not None:
            self._intervals.append((prev["at"], at))
            event["previous_ms"] = at - prev["at"]
            if prev["state"] == "retry_wait":
                event["backoff_ms"] = event["previous_ms"]
        self._events.append(event)
        self._calls[call_id] = event
        self._last = at

    def export(self):
        gaps = [
            _unattributed(a["end"], b["start"], self._intervals)
            for a, b in zip(self._models, self._models[1:])
        ]
        return {
            "run_id": self.run_id,
            "models": deepcopy(self._models),
            "events": deepcopy(self._events),
            "gaps_ms": gaps,
            "requested": len(self._calls),
            "executions": sum(e["state"] == "executing" for e in self._events),
            "backoff_ms": sum(e.get("backoff_ms", 0) for e in self._events),
            "tool_ms": sum(e["previous_ms"] for e in self._events if e.get("executed")),
        }
