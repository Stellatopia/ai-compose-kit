"""Explicit opt-in. Supply a fresh, tool-disabled inference function for each trial."""

import json
import time
from hashlib import sha256
from uuid import uuid4

from bridge import catalog_fixture
from buddy import Run

QUESTIONS = ["现在还能分配多少件 R77？", "请查服务单 K88 的当前进度。", "明天的降水概率是多少？"]
DATA = {"inventory.lookup": {"R77": {"available": 13}}, "ticket.lookup": {"K88": {"state": "paused"}}}


def evaluate(infer, save):
    with catalog_fixture() as (admin, client, discover, tools):
        for repeat in range(3):
            for reverse in (False, True):
                for i in (1, 2, 0):
                    linked = (repeat, reverse, i) == (2, True, 0)
                    if linked:
                        admin.publish(dict(tools[0], attributes={"warehouse": "W10"}), 1)
                    rows = discover()
                    if reverse:
                        rows.reverse()
                    assert len(rows) == 2
                    definitions = [
                        client.get("/tools/" + r["id"] + "/versions/" + str(r["version"])) for r in rows
                    ]
                    query = "请查 R77 的可用库存" if linked else QUESTIONS[i]
                    prompt = (
                        '只做一次工具选择。按问题匹配一个可用工具，严格输出 JSON 对象 {"id":工具ID,"version":版本整数,"args":参数对象}，没有匹配则只输出 null。禁止解释及 Markdown。可选工具：'
                        + json.dumps(definitions, ensure_ascii=False)
                        + "\n问题："
                        + query
                    )
                    run = Run(str(uuid4()))
                    calls = []

                    def adapter(name, version, args, calls=calls):
                        calls.append({"id": name, "version": version, "args": args})
                        return DATA[name][next(iter(args.values()))]

                    record = {
                        "run": run.run_id,
                        "intent": i,
                        "reverse": reverse,
                        "repeat": repeat,
                        "prompt": prompt,
                        "linked": linked,
                        "ok": False,
                        "calls": calls,
                    }
                    start = time.monotonic()
                    try:
                        raw, meta = infer(prompt)
                        record.update(raw=raw, meta=meta)
                        record["result"] = run.execute(raw, rows, client, adapter)
                        receipt = record["receipt"] = run.receipt()
                        expected = [
                            {"id": "inventory.lookup", "version": 2 if linked else 1, "args": {"sku": "R77"}},
                            {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "K88"}},
                            None,
                        ][i]
                        assert json.loads(raw) == expected
                        assert calls == ([] if i == 2 else [expected])
                        assert record["result"] == [{"available": 13}, {"state": "paused"}, None][i]
                        assert receipt["executions"] == len(calls)
                        assert receipt["selection"] == (
                            None if i == 2 else {k: expected[k] for k in ["id", "version"]}
                        )
                        assert [(e["kind"], e["run_id"], e["status"]) for e in receipt["events"]] == [
                            (k, run.run_id, "ok") for k in ["run", "tool"][: 1 + len(calls)]
                        ]
                        if expected:
                            digest = sha256(f"{expected['id']}:{expected['version']}".encode()).hexdigest()
                            assert all(e["definition_digest"] == digest for e in receipt["events"])
                        record["ok"] = True
                    except (AssertionError, ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
                        record["error"] = type(exc).__name__
                    record["seconds"] = time.monotonic() - start
                    save(record)
                    if repeat == 0 and not record["ok"]:
                        return
