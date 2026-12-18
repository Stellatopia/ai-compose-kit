import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace as Options

import pytest
from desk import ToolInvokeError, ask, candidates, digest, init, put
from lot_reader import put as add
from lot_reader import run


class Catalog:
    port = 5000
    capability = "fake-unit-test-only"
    version = 1
    permitted = True

    def list_tools(self, kind):
        definitions = json.loads(Path(__file__).with_name("catalog.json").read_text())
        items = [dict(t, version=self.version) for t in definitions if t["type"] == kind]
        return {"items": items, "total": len(items)}

    def authorize(self, t, v):
        return self.permitted and self.version == v


@pytest.fixture
def context(tmp_path):
    with sqlite3.connect(tmp_path / "desk.sqlite") as db:
        init(db)
        yield (
            db,
            Options(run="sample", library=None, lore_port=5555, model=None, limit=2, budget=4),
            Catalog(),
        )


def select(*_):
    return json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "E71"}}), 4


def test_durable(context):
    db, o, c = context
    question = "查一下 E71 的库存"
    put(db, "inventory", "E71", "45")
    assert ask(db, o, c, question, select)["result"]["value"] == 45
    with sqlite3.connect(db.execute("pragma database_list").fetchone()[2]) as other:
        assert ask(other, o, c, question, None)["replayed"]
    with pytest.raises(ToolInvokeError, match="RUN_CONFLICT"):
        ask(db, o, c, "另一个请求", None)
    put(db, "inventory", "E71", "56")
    with pytest.raises(ToolInvokeError, match="RESULT_DENIED"):
        ask(db, o, c, question, None)
    c.permitted = False
    with pytest.raises(ToolInvokeError, match="TOOL_DENIED"):
        ask(db, o, c, question, None)


@pytest.mark.parametrize("text", ["E71 是什么颜色", "E71 的单价", "请问 E71 天气预报", "请查 E72 的库存"])
def test_no_adapter(context, text):
    db, o, c = context
    res = ask(db, o, c, text, select)
    assert res["calls"] == 0 and res["result"] is None


def pages(context, decisions, other=(), before_second=None):
    db, o, c = context
    actions = iter(decisions)
    count = 0

    def decide(*args, **kw):
        nonlocal count
        count += 1
        if count == 2 and before_second:
            before_second()
        return next(actions), 3

    return run(db, o, c, "W9", "P5", "4", other, decide, candidates, digest)


def test_pages(context):
    db, o, c = context
    for lot, n in enumerate(("1", "2", "8")):
        add(db, "W9", "P5", "L" + str(lot), n)
    o.limit = 4
    got = pages(context, ["START", "SHRINK", "NEXT"])
    assert got["result"] == {"sku": "P5", "quantity": 8, "lot": "L2", "region": "W9"}
    assert got["calls"] == 3 and got["steps"][2]["parent"] == got["steps"][1]["call_id"]
    assert "P5" not in db.execute("SELECT receipt FROM runs").fetchone()[0]
    assert pages(context, [])["replayed"]
    assert db.execute("SELECT COUNT(*) FROM page_reads").fetchone()[0] == 3
    c.version = 2
    with pytest.raises(ToolInvokeError, match="RESULT_DENIED"):
        pages(context, [])


@pytest.mark.parametrize("change", ["version", "revoke", "source"])
def test_dynamic_denial(context, change):
    db, _o, c = context
    add(db, "W9", "P6", "L1", "9")

    def changed():
        if change == "version":
            c.version = 2
        if change == "revoke":
            c.permitted = False
        if change == "source":
            add(db, "W9", "P6", "L1", "10")

    denied = pages(context, ["START", "ALTERNATE"], ["P6"], changed)
    assert denied["calls"] == 1 and denied["result"] is None and denied["status"] == "blocked"


def test_budget(context):
    db, o, _ = context
    add(db, "W9", "P6", "L1", "9")
    assert pages(context, ["START", "ALTERNATE"])["status"] == "empty"
    o.run = "new"
    o.budget = 1
    assert pages(context, ["START"], ["P6"])["status"] == "budget"


@pytest.mark.parametrize(
    "kind,field,before,after,value",
    [("inventory", "warehouse", "W9", "W1", 45), ("ticket", "queue", "Q4", "Q9", "assigned")],
)
def test_current_location(context, kind, field, before, after, value):
    db, o, client = context
    o.run = "before" + kind
    original = client.list_tools

    def listing(key):
        page = original(key)
        if key == kind and client.version == 2:
            page["items"][0]["attributes"][field] = after
        return page

    client.list_tools = listing

    def model(*_):
        key = "sku" if kind == "inventory" else "ticket_id"
        return json.dumps({"id": kind + ".lookup", "version": client.version, "args": {key: "E71"}}), 1

    question = "查 E71 的库存" if kind == "inventory" else "查工单 E71 的当前状态"
    put(db, kind, "E71", str(value))
    first = ask(db, o, client, question, model)
    assert first["result"] is not None, first.get("error")
    assert first["result"]["value"] == value
    client.version = 2
    o.run = "after" + kind
    assert ask(db, o, client, question, model)["status"] == "empty"
    put(db, kind, "E71", str(value), scope=after)
    o.run = "filled" + kind
    assert ask(db, o, client, question, model)["result"]["scope"] == after


@pytest.mark.parametrize("kind,old,new", [("inventory", "W9", "W1"), ("ticket", "Q4", "Q2")])
def test_scoped_evidence(context, monkeypatch, kind, old, new):
    import sys

    import desk

    db, o, c = context
    o.library = "e68ed3df-80c3-41c8-9713-1c429f5eaba8"
    calls = []
    monkeypatch.setitem(sys.modules, "query", Options(QueryError=ValueError))

    def read(*args):
        calls.append(args[1])
        return {"value": 13}

    monkeypatch.setattr(desk, "source", read)

    def lookup():
        return desk.lookup(db, o, kind + ".lookup", "E71", c, c.version)

    with pytest.raises(ToolInvokeError, match="LIBRARY_UNBOUND"):
        lookup()
    assert not calls
    with pytest.raises(ToolInvokeError, match="SCOPE_MISMATCH"):
        desk.bind(db, o.library, kind, new, c)
    for _ in range(2):
        assert desk.bind(db, o.library, kind, old, c)["scope"] == old
    assert lookup()["value"] == 13
    assert calls == [o.library]
    orig = c.list_tools

    def listing(name):
        page = orig(name)
        page["items"][0]["attributes"]["warehouse" if kind == "inventory" else "queue"] = new
        return page

    c.version = 2
    c.list_tools = listing
    with pytest.raises(ToolInvokeError, match="SCOPE_MISMATCH"):
        lookup()
    with pytest.raises(ToolInvokeError, match="SCOPE_MISMATCH"):
        desk.bind(db, o.library, kind, new, c)
    assert calls == [o.library]


@pytest.mark.parametrize("kind,scope", [("inventory", "W9"), ("ticket", "Q4")])
def test_rejected_binding_never_enters_adapter(context, monkeypatch, kind, scope):
    import desk

    db, o, c = context
    o.library = "49dab4f3-2848-4e44-9301-fa80b4882255"
    invoked = []
    original = desk.lookup

    def observe(*args):
        invoked.append(True)
        return original(*args)

    monkeypatch.setattr(desk, "lookup", observe)

    def model(*_):
        key = "sku" if kind == "inventory" else "ticket_id"
        return json.dumps({"id": kind + ".lookup", "version": c.version, "args": {key: "E71"}}), 1

    q = "查 E71 的库存" if kind == "inventory" else "查工单 E71 的当前状态"
    for error in ("LIBRARY_UNBOUND", "SCOPE_MISMATCH"):
        o.run = "bare" + kind + error[:3]
        if error == "SCOPE_MISMATCH":
            desk.bind(db, o.library, kind, scope, c)
            listing = c.list_tools

            def changed(k, listing=listing):
                page = listing(k)
                if k == kind:
                    page["items"][0]["attributes"]["warehouse" if kind == "inventory" else "queue"] = (
                        "W1" if kind == "inventory" else "Q8"
                    )
                return page

            c.list_tools = changed
            c.version = 2
        response = desk.ask(db, o, c, q, model)
        assert response.get("error") == error
        assert response["calls"] == 0 and not invoked
        assert desk.ask(db, o, c, q, model)["calls"] == 0 and not invoked


def test_query_timeline_contains_no_question_or_identifier(context, monkeypatch):
    import time

    import desk

    db, o, c = context
    o.run = "timings"

    def slow(*args):
        time.sleep(0.025)
        return {"value": 4, "revision": 1, "scope": "W9"}

    monkeypatch.setattr(desk, "lookup", slow)
    result = ask(db, o, c, "查一下 E71 的库存", select)
    assert result["status"] == "found"
    payload = db.execute("SELECT receipt FROM runs").fetchone()[0]
    assert not any(s in payload for s in ("E71", c.capability, "查一下", "W9"))
    metrics = json.loads(payload)
    assert metrics["proposed"] == 1 and metrics["calls"] == 1
    assert metrics["adapter_ms"] >= 20 and metrics["authorization_checks"] >= 1
    assert metrics["adapter_started_ms"] >= metrics["model_started_ms"]
    assert metrics["argument_names"] == ["sku"]
    assert metrics["queue_ms"] is None and metrics["cost"] is None


def test_multistep_timing_and_failed_model(context):
    db, o, c = context
    o.run = "step-timings"
    add(db, "W9", "P5", "L1", "10")
    response = pages(context, ["START"])
    step = response["steps"][0]
    assert step["attempt"] == 1 and step["finished_ms"] >= step["started_ms"]
    assert step["tool_started_ms"] >= step["started_ms"]
    assert step["gap_ms"] is None and step["queue_ms"] is None
    o.run = "fail-model"

    def broken(*_):
        raise TimeoutError("secret input")

    failed = ask(db, o, c, "查一下 E71 的库存", broken)
    assert failed["calls"] == 0 and failed["model_ms"] >= 0 and failed["error"] == "TimeoutError"
    assert "secret input" not in json.dumps(failed)
