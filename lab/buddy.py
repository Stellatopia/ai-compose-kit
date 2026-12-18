"""Single-use, scoped Buddy call. No dynamic code dispatch."""

import json
from copy import deepcopy
from hashlib import sha256
from threading import Lock
from types import MappingProxyType

from s01 import selection
from s02 import SCOPE, _event, invoke

from ai_compose_kit.telemetry import TraceStore

TRAILS = MappingProxyType({"Aster": "Amber trail, 812 m", "Birch": "Violet trail, 706 m"})


class Session:
    """Retain consumed IDs for the lifetime of this trusted local session."""

    def __init__(self):
        self._runs = {}
        self._lock = Lock()

    def run(self, run_id):
        with self._lock:
            if run_id not in self._runs:
                self._runs[run_id] = Run(run_id)
            return self._runs[run_id]


class Run:
    def __init__(self, run_id):
        self.lock = Lock()
        self.run_id = run_id
        self.trace = TraceStore(SCOPE)
        self.chosen = None
        self.executions = 0
        self.finished = False

    def execute(self, raw, rows, client, adapter=None):
        with self.lock:
            if self.finished:
                raise ValueError("run already consumed")
            self.finished = True
        choice = selection(raw, rows)
        if not choice:
            # An abstention is the bare word null, allowing the whitespace of JSON around it.
            # Any other whitespace (a no-break space, an em space) or a quoted or embedded null
            # is not one: it is a selection that cannot be used.
            abstain = type(raw) is str and raw.strip(" \t\r\n") == "null"
            self.trace.ingest(
                _event(
                    self.run_id + "-root",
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
            client, self.run_id, choice["id"], choice["version"], choice["args"], lookup, self.trace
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
