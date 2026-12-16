"""Single-use, scoped Buddy call. No dynamic code dispatch."""

import json
from types import MappingProxyType

from s01 import selection
from s02 import SCOPE, invoke

from ai_compose_kit.telemetry import TraceStore

TRAILS = MappingProxyType({"Aster": "Amber trail, 812 m", "Birch": "Violet trail, 706 m"})


class Run:
    def __init__(self, run_id):
        self.run_id = run_id
        self.trace = TraceStore(SCOPE)
        self.chosen = None
        self.executions = 0
        self.finished = False

    def execute(self, raw, rows, client):
        if self.finished:
            raise ValueError("run already consumed")
        self.finished = True
        choice = selection(raw, rows)
        if not choice:
            return None
        self.chosen = {k: choice[k] for k in ("id", "version")}

        def lookup(key):
            self.executions += 1
            return TRAILS.get(key, "No trail found")

        return invoke(
            client, self.run_id, choice["id"], choice["version"], choice["args"], lookup, self.trace
        )

    def receipt(self):
        return {
            "run_id": self.run_id,
            "selection": self.chosen,
            "executions": self.executions,
            "events": self.trace.query(self.run_id, scope=SCOPE) if self.chosen else [],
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
