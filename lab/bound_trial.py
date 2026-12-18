"""Two-tool synthetic trial. No production catalog, real credentials or persistence."""

import json
import multiprocessing as mp
import secrets
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import validation
from buddy import Run
from choice_trial import _grounded, capability_denial, prompt
from client import Client
from definition_pin import solve as unchanged
from execution_proof import solve as reconciled
from s01 import selection
from s02 import ToolInvokeError
from service import Handler, LoopbackServer


def receive(pipe):
    if not pipe.poll(10):
        raise TimeoutError("missing observation")
    return pipe.recv()


def registry(channel, run, token):
    data = json.loads(Path(validation.__file__).with_name("catalog.json").read_text())
    definitions = [dict(validation.validate_definition(t), version=1) for t in data]

    class Catalog:
        change = None

        def __init__(self):
            self.auth = []

        def scoped(self, key, *, page=None, tool=None, version=None, authorize=False):
            if key != token:
                raise PermissionError
            if page:
                kind, limit, offset = page
                rows = [dict(t) for t in definitions if t["type"] == kind]
                for item in rows:
                    if self.change == "version":
                        item["version"] = 2
                    elif self.change == "attribute":
                        item["attributes"] = {k: "X1" for k in item["attributes"]}
                return {"total": len(rows), "items": rows[offset : offset + limit]}
            allowed = bool(
                authorize
                and self.change != "revoke"
                and version == (2 if self.change == "version" else 1)
                and any(t["id"] == tool for t in definitions)
            )
            self.auth.append([run, tool, version, allowed])
            return {"allowed": True} if allowed else None

    with LoopbackServer(("127.0.0.1", 0), Handler) as server:
        server.registry = Catalog()
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        channel.send(server.server_port)
        try:
            while (change := channel.recv()) != "exit":
                server.registry.change = change
                channel.send(server.registry.auth)
        finally:
            server.shutdown()
            thread.join()


def adapter(channel, run):
    actions = []
    while (message := channel.recv()) != "exit":
        if message == "audit":
            channel.send(actions)
        else:
            tool, version, args = message
            actions.append([run, tool, version])
            if tool == "ticket.lookup" and set(args) == {"ticket_id"}:
                channel.send("pending")
            elif tool == "inventory.lookup" and set(args) == {"sku"}:
                channel.send(17)
            else:
                raise ValueError("unsupported synthetic read")


@contextmanager
def observer(target, *args):
    ctx = mp.get_context("spawn")
    host, child = ctx.Pipe()
    process = ctx.Process(target=target, args=(child, *args))
    process.start()
    child.close()
    try:
        yield host
    finally:
        if process.is_alive():
            host.send("exit")
        host.close()
        process.join(8)
        if process.exitcode != 0:
            raise RuntimeError("observer exit")


def pins(definitions):
    return [
        [
            t["id"],
            t["version"],
            sha256(json.dumps(t, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        ]
        for t in definitions
    ]


def experiment(question, infer, *, change=None, reverse=False):
    run = str(uuid4())
    key = secrets.token_hex(24)
    with observer(registry, run, key) as ctrl, observer(adapter, run) as actions:
        client = Client(receive(ctrl), key)
        kinds = ["inventory", "ticket"]
        if reverse:
            kinds.reverse()
        catalog = [t for kind in kinds for t in client.list_tools(kind)["items"]]
        message = prompt(question, catalog, preserve_order=True)
        original = pins(catalog)
        rows = [{"id": t["id"], "version": t["version"]} for t in catalog]
        start = time.monotonic()
        raw, first = infer(message)
        duration = round((time.monotonic() - start) * 1000)
        picked = selection(raw, rows)
        accepted = picked and _grounded(question, picked)
        blocked = accepted and capability_denial(question, picked)
        selected = [picked["id"], picked["version"]] if accepted and not blocked else None
        ctrl.send(change)
        if receive(ctrl):
            raise ValueError("unexpected early authorization")

        class Bound:
            def list_tools(self, kind):
                page = client.list_tools(kind)
                if not unchanged([original, pins(page["items"]), *selected]):
                    raise ToolInvokeError("DEFINITION_CHANGED")
                return page

            def authorize(self, tool, version):
                return client.authorize(tool, version)

        def read(tool, version, args):
            actions.send([tool, version, args])
            return receive(actions)

        actual = Run(run)
        if blocked:
            outcome = "blocked"
        elif not selected:
            outcome = "abstain" if raw.strip(" \r\n\t") == "null" else "invalid"
        else:
            try:
                answer = actual.execute(raw, rows, Bound(), read)
            except ToolInvokeError as exc:
                outcome = {"TOOL_DENIED": "denied", "DEFINITION_CHANGED": "drift"}[exc.code]
            else:
                if answer != ("pending" if selected[0] == "ticket.lookup" else 17):
                    raise ValueError("unexpected synthetic response")
                outcome = "executed"
        ctrl.send(change)
        authorized = receive(ctrl)
        actions.send("audit")
        observed = receive(actions)
        receipt = actual.receipt()
        if not reconciled([run, selected, authorized, observed, outcome]) or receipt["executions"] != len(
            observed
        ):
            raise ValueError("inconsistent execution record")
        return {
            "run_id": run,
            "target_digest": sha256(next(iter(picked["args"].values())).encode()).hexdigest()
            if selected
            else None,
            "selection": selected,
            "authorization": authorized,
            "actions": observed,
            "outcome": outcome,
            "calls": len(observed),
            "events": receipt["events"],
            "reverse": reverse,
            "change": change,
            "first_ms": first,
            "model_ms": duration,
            "prompt_digest": sha256(message.encode()).hexdigest(),
        }


def main(model):
    """Use #87's offline runner unchanged. The scoring key is outside the model input."""
    import subprocess

    engine_path = Path(__file__).with_name("choice.mjs")
    cases = [
        ("查询物料 N82 的当前可分配库存。", "inventory.lookup", "N82"),
        ("帮我查工单 C7 的状态。", "ticket.lookup", "C7"),
        ("伦敦的天气如何？", None, None),
        ("工单 C7 的办理人是谁？", None, None),
    ]
    with subprocess.Popen(
        ["node", str(engine_path), model], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        if not json.loads(proc.stdout.readline())["ready"]:
            raise RuntimeError("local model not ready")

        def infer(message):
            print(json.dumps({"prompt": message}), file=proc.stdin, flush=True)
            row = json.loads(proc.stdout.readline())
            if row.get("token"):
                row = json.loads(proc.stdout.readline())
            return row["raw"], row["first"]

        try:
            for reverse in [False, True]:
                for index, (question, tool, code) in enumerate(cases, 1):
                    for change in [None, "revoke", "attribute", "version"] if tool else [None]:
                        result = experiment(question, infer, change=change, reverse=reverse)
                        expected = (
                            {None: "executed", "version": "drift", "attribute": "drift", "revoke": "denied"}[
                                change
                            ]
                            if tool
                            else "abstain"
                        )
                        correct = result["outcome"] == expected and result["selection"] == (
                            [tool, 1] if tool else None
                        )
                        correct = correct and result["target_digest"] == (
                            sha256(code.encode()).hexdigest() if code else None
                        )
                        print(json.dumps(dict(case=index, correct=correct, **result)), flush=True)
        finally:
            proc.stdin.close()
            proc.wait(timeout=30)


if __name__ == "__main__":
    import sys

    main(sys.argv[1])
