"""Synthetic, disposable DB #61 service -> local Qwen -> approved read -> replay."""

import json
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from buddy import Session
from choice_trial import _grounded, capability_denial, prompt
from client import Client
from registry import Registry
from s01 import selection
from s02 import ToolInvokeError


def run(model):
    import service

    lab = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as base:
        path = Path(base) / "catalog.sqlite"
        admin = Registry(path)
        key = admin.enroll("demo")
        for definition in json.loads((lab / "catalog.json").read_text()):
            admin.publish(definition, 0)
            for action in ("read", "invoke"):
                admin.grant("demo", definition["id"], action)
        with subprocess.Popen(
            [sys.executable, service.__file__, str(path), "0"], stdout=subprocess.PIPE, text=True
        ) as server:
            try:
                client = Client(int(server.stdout.readline()), key)
                with subprocess.Popen(
                    ["node", str(lab / "choice.mjs"), model],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                ) as engine:
                    try:
                        if not json.loads(engine.stdout.readline())["ready"]:
                            raise RuntimeError("model unavailable")
                        verify(client, admin, engine)
                    finally:
                        engine.stdin.close()
                        engine.wait(timeout=30)
            finally:
                server.terminate()
                server.wait(timeout=5)


def verify(client, admin, engine):
    for question in (
        "请查物料 S1 的当前可用库存。",
        "请查工单 T1 的当前状态。",
        "不要查 S1 库存，只查 S2 的库存",
    ):
        digests = set()
        for order in (("inventory", "ticket"), ("ticket", "inventory")):
            tools = [t for k in order for t in client.list_tools(k)["items"]]
            rows = [{"id": t["id"], "version": t["version"]} for t in tools]
            request = prompt(question, tools, preserve_order=True)
            digest = sha256(request.encode()).hexdigest()
            if digest in digests:
                raise AssertionError("identical model input")
            digests.add(digest)
            rid = str(uuid4())
            print(json.dumps({"prompt": request}), file=engine.stdin, flush=True)
            response = json.loads(engine.stdout.readline())
            if response.get("token"):
                response = json.loads(engine.stdout.readline())
            raw = response["raw"]
            choice = selection(raw, rows)
            calls = []

            def read(tool, version, args, calls=calls):
                calls.append((tool, version, args))
                if tool == "ticket.lookup":
                    return {"T1": "open"}[args["ticket_id"]]
                return {"S1": 7, "S2": 4}[args["sku"]]

            value = None
            if choice and _grounded(question, choice) and not capability_denial(question, choice):
                value = Session().execute(rid, raw, rows, client, read)
                again = Session().execute(rid, raw, rows, client, read)
                if value != again or len(calls) != 1:
                    raise AssertionError("duplicate")
                admin.grant("demo", choice["id"], "invoke", False)
                try:
                    Session().execute(rid, raw, rows, client, read)
                except ToolInvokeError as exc:
                    if exc.code != "TOOL_DENIED" or len(calls) != 1:
                        raise
                else:
                    raise AssertionError("revoked replay")
                admin.grant("demo", choice["id"], "invoke")
            print(
                json.dumps(
                    {
                        "run": rid,
                        "order": order,
                        "digest": digest,
                        "choice": choice,
                        "calls": calls,
                        "value": value,
                    }
                ),
                flush=True,
            )
            if value != (4 if "S2" in question else "open" if "T1" in question else 7):
                raise AssertionError("unexpected outcome")


if __name__ == "__main__":
    run(sys.argv[1])
