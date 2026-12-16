"""Run with a disposable operator fixture. Production clients require only client.py."""

import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import Thread

from client import Client
from s01 import discover

MANIFEST = json.dumps(
    {
        "schema_version": 1,
        "tools": [{"id": "tool.read", "name": "Lookup a trail"}],
        "skills": [{"id": "skill.map", "requires": ["tool.read"], "uses": []}],
    }
).encode()


@contextmanager
def fixture():
    sys.path.append(str(Path(__file__).resolve().parents[2] / "db" / "lab"))
    from service import serve

    with tempfile.TemporaryDirectory() as tmp, serve(Path(tmp) / "demo.db") as server:
        admin = server.registry
        capability = admin.enroll("guest")
        admin.publish({"id": "tool.read", "type": "lookup", "attributes": {"max_length": 32}}, 0)
        admin.publish({"id": "tool.other", "type": "lookup", "attributes": {"max_length": 8}}, 0)
        for action in ["read", "invoke"]:
            admin.grant("guest", "tool.read", action)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            client = Client(server.server_port, capability)
            rows = discover(client, "lookup", MANIFEST, ["skill.map"])
            assert rows == [{"id": "tool.read", "version": 1}]
            yield admin, client, rows
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    with fixture() as (_, client, rows):
        print(json.dumps(rows))
