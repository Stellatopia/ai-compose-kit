"""Single-use, scoped Buddy call. No dynamic code dispatch."""

import json
from copy import deepcopy
from hashlib import sha256
from threading import Lock
from types import MappingProxyType
from typing import ClassVar

from s01 import selection
from s02 import SCOPE, _event, event_ids, invoke

from ai_compose_kit.telemetry import TraceStore

TRAILS = MappingProxyType({"Aster": "Amber trail, 812 m", "Birch": "Violet trail, 706 m"})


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
        self.executions = 0
        self.finished = False

    def execute(self, raw, rows, client, adapter=None, *, call_id="lookup"):
        with self.lock:
            if self.finished:
                raise ValueError("run already consumed")
            self.finished = True
        if type(call_id) is not str or not call_id.strip():
            raise ValueError("invalid request identity")
        event_ids(self.run_id, call_id)
        if not self.replay:
            return self._perform(raw, rows, client, adapter, call_id)
        proposal = selection(raw, rows)
        if not proposal:
            return self._perform(raw, rows, client, adapter, call_id)
        identity = (client.port, sha256(client.capability.encode()).digest(), self.run_id, call_id)
        fingerprint = sha256(json.dumps(proposal, sort_keys=True).encode()).digest()
        with Session._guard:
            slot = Session._requests.setdefault(identity, _Request(fingerprint))
        with slot.lock:
            if fingerprint != slot.fingerprint:
                raise ValueError("conflicting request")
            if slot.started:
                # Revalidate current definition and privileges. No second adapter call.
                from s02 import authorize_request

                authorize_request(client, proposal["id"], proposal["version"], proposal["args"])
                if not slot.done:
                    raise ValueError("previous outcome unknown")
                self.chosen = deepcopy(slot.chosen)
                self.trace = slot.trace
                self.executions = slot.executions
                return deepcopy(slot.value)
            slot.started = True
            value = self._perform(raw, rows, client, adapter, call_id)
            slot.value, slot.chosen = deepcopy(value), deepcopy(self.chosen)
            slot.trace, slot.executions = self.trace, self.executions
            slot.done = True
            return value

    def _perform(self, raw, rows, client, adapter, call_id):
        choice = selection(raw, rows)
        if not choice:
            # An abstention is the bare word null, allowing the whitespace of JSON around it.
            # Any other whitespace (a no-break space, an em space) or a quoted or embedded null
            # is not one: it is a selection that cannot be used.
            abstain = type(raw) is str and raw.strip(" \t\r\n") == "null"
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
                return adapter(choice["id"], choice["version"], dict(choice["args"]))
            return TRAILS.get(key, "No trail found")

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
            "events": deepcopy(self.trace.query(self.run_id, scope=SCOPE)) if self.finished else [],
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
