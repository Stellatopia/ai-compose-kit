"""Opt-in #77 replay using an independently counted inventory endpoint and a local model."""

import json
import multiprocessing as mp
import secrets
import subprocess
import sys
import threading
from pathlib import Path

import validation
from client import Client
from counted_pages import exercise
from read_scope import solve as bind
from receipt_audit import audit
from registry_audit import solve as reconcile
from service import Handler, LoopbackServer


def serve(pipe, token):
    """Use the real read-only Handler with a synthetic changing permission store."""

    class Fixture:
        change = None

        def __init__(self):
            self.calls = []

        def scoped(self, key, *, page=None, tool=None, version=None, authorize=False):
            if key != token:
                raise PermissionError()
            if page:
                kind, limit, offset = page
                defs = json.loads(Path(validation.__file__).with_name("catalog.json").read_text())
                rows = [dict(validation.validate_definition(t), version=1) for t in defs if t["type"] == kind]
                return {"items": rows[offset : offset + limit], "total": len(rows)}
            current = 2 if self.change == "version" else 1
            allowed = (
                authorize and tool == "inventory.lookup" and version == current and self.change != "revoke"
            )
            self.calls.append([len(self.calls) + 1, version, current, allowed])
            return {"allowed": True} if allowed else None

    with LoopbackServer(("127.0.0.1", 0), Handler) as server:
        server.registry = Fixture()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        pipe.send(server.server_port)
        while (change := pipe.recv()) != "exit":
            server.registry.change = change
            pipe.send(server.registry.calls)
        server.shutdown()
        thread.join()


def receive(channel):
    if not channel.poll(8):
        raise TimeoutError("registry observation")
    return channel.recv()


def replay(decide, scenario, change=None, when=2, *, alternate=False):
    if not __debug__:
        raise RuntimeError("Replay requires Python assertions")
    ctrl, child = mp.get_context("spawn").Pipe()
    token = secrets.token_hex(24)
    proc = mp.get_context("spawn").Process(target=serve, args=(child, token))
    proc.start()
    child.close()
    try:
        client = Client(receive(ctrl), token)
        (item,) = client.list_tools("inventory")["items"]
        scope = {"region": "EU", "sku": "R77", "alternate": alternate}
        permitted = []
        observed = []

        def choose(status, notify):
            action = decide(item["description"], status, notify)
            args = bind([status, action, scope])
            if args is None:
                return "STOP"
            permitted.append(args)
            return action

        def check():
            nonlocal observed
            turn = len(permitted)
            fault = change if turn == when else None
            ctrl.send(fault)
            observed = receive(ctrl)
            assert len(observed) == turn - 1
            if fault == "disconnect":
                ctrl.send("exit")
                proc.join(8)
                assert proc.exitcode == 0
            return client.authorize(item["id"], item["version"])

        result = exercise(scenario, choose, preflight=check, streaming=True)
        report = audit(result)
        if proc.is_alive():
            ctrl.send(None)
            observed = receive(ctrl)
        for i, row in enumerate(result["receipts"]):
            assert permitted[i] == {key: row[key] for key in ("region", "sku", "limit", "cursor")}
        reason = result["stop"]
        if reason == "revoked" and observed and observed[-1][2] != 1:
            reason = "stale"
        ids = [r["call_id"] for r in report]
        if reason == "invalid":
            assert len(observed) == len(ids) and all(
                row == [i, 1, 1, True] for i, row in enumerate(observed, 1)
            )
        else:
            assert reconcile([observed, ids, reason])
        return {
            "reason": reason,
            "run": result["trace"]["run_id"],
            "trace": result["trace"],
            "calls": report,
            "registry": observed,
            "hit": result["hit"],
        }
    finally:
        if proc.is_alive():
            ctrl.send("exit")
        proc.join(8)
        ctrl.close()
        assert proc.exitcode == 0


CASES = [
    ("direct", None, False, "done", 1),
    ("pages", None, False, "done", 3),
    ("empty", None, True, "done", 2),
    ("empty", None, False, "invalid", 1),
    ("pages", "revoke", False, "revoked", 1),
    ("pages", "version", False, "stale", 1),
    ("pages", "disconnect", False, "auth_unavailable", 1),
]


def main(path):
    with subprocess.Popen(
        ["node", str(Path(__file__).with_name("pages.mjs")), path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as model:
        try:
            assert json.loads(model.stdout.readline())["ready"]

            def choose(description, status, on_token):
                feedback = "Fresh request" if status == "fresh" else "Last tool response: " + status
                print(json.dumps({"prompt": description + ". " + feedback}), file=model.stdin, flush=True)
                message = json.loads(model.stdout.readline())
                if message.get("token"):
                    on_token()
                    message = json.loads(model.stdout.readline())
                return message["raw"].strip()

            passed = True
            for name, change, alternate, expected, count in CASES:
                record = replay(choose, name, change, alternate=alternate)
                ok = (
                    record["reason"] == expected
                    and len(record["calls"]) == count
                    and record["hit"] == (expected == "done")
                )
                print(json.dumps(dict(scenario=name, change=change, ok=ok, **record)), flush=True)
                passed &= ok
            if not passed:
                raise SystemExit("model replay incomplete")
        finally:
            model.stdin.close()
            model.wait(timeout=30)


if __name__ == "__main__":
    main(sys.argv[1])
