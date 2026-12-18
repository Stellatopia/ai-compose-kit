"""Single-use, scoped Buddy call. No dynamic code dispatch."""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from types import MappingProxyType
from typing import ClassVar

from s01 import selection
from s02 import SCOPE, ToolInvokeError, _event, event_ids, invoke

from ai_compose_kit.telemetry import TraceStore

TRAILS = MappingProxyType({"Aster": "Amber trail, 812 m", "Birch": "Violet trail, 706 m"})


@dataclass(frozen=True)
class VisibleResult:
    """Trusted adapter result with a live, read-only source check.

    Return this for revocable data. Bind the original subject in the check,
    and compare all source IDs, revisions and hashes against current access.
    Only the value crosses the call boundary, never the checker.
    """

    value: object
    check: Callable[[object], bool]

    def read(self):
        snapshot = deepcopy(self.value)
        try:
            allowed = self.check(deepcopy(snapshot))
        except (OSError, ValueError, LookupError, ToolInvokeError):
            raise ToolInvokeError("RESULT_DENIED") from None
        if allowed is not True:
            raise ToolInvokeError("RESULT_DENIED")
        return snapshot


class _Request:
    def __init__(self, fingerprint):
        self.lock = Lock()
        self.fingerprint = fingerprint
        self.done = False
        self.started = False


class Session:
    """Retain consumed IDs for the lifetime of this trusted local session."""

    # Shared by trusted local sessions, never across credentials. Do not evict a live key.
    _requests: ClassVar[dict] = {}
    _guard = Lock()

    def execute(self, run_id, raw, rows, client, adapter=None, *, call_id="lookup"):
        """Retryable boundary. Explicit Run handles still allow a single consumption."""
        return Run(run_id, replay=True).execute(raw, rows, client, adapter, call_id=call_id)

    def __init__(self):
        self._runs = {}
        self._lock = Lock()

    def run(self, run_id):
        with self._lock:
            if run_id not in self._runs:
                self._runs[run_id] = Run(run_id, replay=True)
            return self._runs[run_id]


class Run:
    def __init__(self, run_id, replay=False):
        self.replay = replay
        self.lock = Lock()
        self.run_id = run_id
        self.trace = TraceStore(SCOPE)
        self.chosen = None
        self._visibility = None
        self.executions = 0
        self.finished = False
        self._has_trace = False

    def execute(self, raw, rows, client, adapter=None, *, call_id="lookup"):
        with self.lock:
            if self.finished:
                raise ValueError("run already consumed")
            self.finished = True
        if type(call_id) is not str or not call_id.strip():
            raise ValueError("invalid request identity")
        event_ids(self.run_id, call_id)
        proposal = selection(raw, rows)
        if not self.replay:
            return self._perform(raw, proposal, client, adapter, call_id)
        secret = getattr(client, "capability", None)
        if type(secret) is not str or not secret:
            # Unbound diagnostic runs can only report a non-action.
            if proposal:
                raise ValueError("missing client identity")
            return self._perform(raw, proposal, client, adapter, call_id)
        identity = (client.port, sha256(secret.encode()).digest(), self.run_id, call_id)
        if proposal:
            message = json.dumps(proposal, sort_keys=True).encode()
        elif type(raw) is str and raw.strip(" \t\r\n") == "null":
            message = b"null"
        else:
            message = b"invalid:" + (raw.encode("utf-8", "surrogatepass") if type(raw) is str else b"")
        fingerprint = sha256(message).digest()
        with Session._guard:
            slot = Session._requests.setdefault(identity, _Request(fingerprint))
        with slot.lock:
            if fingerprint != slot.fingerprint:
                raise ValueError("conflicting request")
            if slot.started:
                # Revalidate current definition and privileges. No second adapter call.
                from s02 import authorize_request

                if proposal:
                    authorize_request(client, proposal["id"], proposal["version"], proposal["args"])
                if not slot.done:
                    raise ValueError("previous outcome unknown")
                result = slot.visible.read() if slot.visible is not None else deepcopy(slot.value)
                self.chosen = deepcopy(slot.chosen)
                self.trace = slot.trace
                self._has_trace = True
                self.executions = slot.executions
                return result
            slot.started = True
            value = self._perform(raw, proposal, client, adapter, call_id)
            slot.value, slot.chosen = deepcopy(value), deepcopy(self.chosen)
            slot.visible = (
                VisibleResult(slot.value, self._visibility) if self._visibility is not None else None
            )
            slot.trace, slot.executions = self.trace, self.executions
            slot.done = True
            return value

    def _perform(self, raw, choice, client, adapter, call_id):
        if not choice:
            # An abstention is the bare word null, allowing the whitespace of JSON around it.
            # Any other whitespace (a no-break space, an em space) or a quoted or embedded null
            # is not one: it is a selection that cannot be used.
            abstain = type(raw) is str and raw.strip(" \t\r\n") == "null"
            self._has_trace = True
            self.trace.ingest(
                _event(
                    event_ids(self.run_id, call_id)[0],
                    self.run_id,
                    "run",
                    None,
                    sha256(b"no selection").hexdigest(),
                    0,
                    "ok" if abstain else "failed",
                    None if abstain else "BAD_SELECTION",
                ),
                scope=SCOPE,
            )
            return None
        self.chosen = {k: choice[k] for k in ("id", "version")}

        def lookup(key):
            if adapter is None and choice["id"] != "tool.read":
                raise ValueError("no bound adapter")
            self.executions += 1
            if adapter is not None:
                result = adapter(choice["id"], choice["version"], dict(choice["args"]))
                if isinstance(result, VisibleResult):
                    self._visibility = result.check
                    return result.read()
                return result
            return TRAILS.get(key, "No trail found")

        self._has_trace = True
        return invoke(
            client,
            self.run_id,
            choice["id"],
            choice["version"],
            choice["args"],
            lookup,
            self.trace,
            call_id=call_id,
        )

    def receipt(self):
        """What this run recorded, as copies.

        Changing a receipt, down to a nested event, changes neither the run nor a later receipt.
        """
        return {
            "run_id": self.run_id,
            "selection": deepcopy(self.chosen),
            "executions": self.executions,
            "events": deepcopy(self.trace.query(self.run_id, scope=SCOPE)) if self._has_trace else [],
        }


if __name__ == "__main__":
    import sys
    import uuid

    from bridge import fixture

    with fixture() as (_, client, rows):
        run = Run(str(uuid.uuid4()))
        print(json.dumps({"run_id": run.run_id, "candidates": rows}), flush=True)
        result = run.execute(sys.stdin.readline(), rows, client)
        print(json.dumps({"answer": result, "receipt": run.receipt()}))
