# test_s02.py
import unittest

import s02
from s02 import ToolInvokeError, invoke

PAGE = {
    "items": [
        {"id": "tool.write", "type": "lookup", "version": 2},
        {"id": "tool.read", "type": "lookup", "version": 1, "attributes": {"max_length": 32}},
    ],
    "total": 2,
}
ARGS = {"query": "abc"}


class FakeClient:
    def __init__(self, page=PAGE, allowed=True, boom=False):
        self.page, self.allowed, self.boom = page, allowed, boom
        self.listed, self.authz = 0, 0

    def list_tools(self, kind):
        self.listed += 1
        if self.boom:
            raise RuntimeError("x")
        return self.page

    def authorize(self, tool_id, version):
        self.authz += 1
        return self.allowed


class FakeTrace:
    def __init__(self):
        self.events = []

    def ingest(self, event, scope=None):
        assert scope == ("app", "owner-x")
        self.events.append(event)

    def query(self, run_id, scope=None):
        assert scope == ("app", "owner-x")
        return [e for e in self.events if e["run_id"] == run_id]


def run(**kw):
    state = {"calls": []}
    client = kw.pop("client", FakeClient())
    trace = kw.pop("trace", FakeTrace())
    base = {"run_id": "R", "tool_id": "tool.read", "version": 1, "args": ARGS, "trace": trace}
    base.update(kw)
    base["lookup"] = lambda q: state["calls"].append(q) or "RES:" + q
    return client, trace, state, invoke(client, **base)


class InvokeTest(unittest.TestCase):
    def test_happy(self):
        client, trace, state, res = run()
        self.assertEqual(res, "RES:abc")
        self.assertEqual(state["calls"], ["abc"])
        self.assertEqual((client.listed, client.authz), (1, 1))
        ev = trace.query("R", scope=s02.SCOPE)
        self.assertEqual([e["kind"] for e in ev], ["run", "tool"])
        self.assertEqual(ev[1]["parent_id"], "R-root")
        self.assertEqual(len({e["event_id"] for e in ev}), 2)
        for e in ev:
            self.assertEqual((e["status"], e["error"]), ("ok", None))
            self.assertEqual(len(e["definition_digest"]), 64)
            self.assertGreaterEqual(e["elapsed_ms"], 0)

    def test_failures(self):
        cases = (
            [
                ("UNKNOWN_TOOL", {"tool_id": "tool.write"}),
                ("UNKNOWN_TOOL", {"client": FakeClient(page={"items": [], "total": 0})}),
            ]
            + [("BAD_VERSION", {"version": v}) for v in (True, 0, -1, "1", 1.0, 2, None)]
            + [
                ("BAD_ARGS", {"args": a})
                for a in (
                    {},
                    {"query": " "},
                    {"query": "x" * 33},
                    {"query": 5},
                    {"query": "a", "z": 1},
                    "abc",
                    None,
                )
            ]
            + [
                ("TOOL_DENIED", {"client": FakeClient(allowed=False)}),
            ]
        )
        for code, kw in cases:
            calls = []
            client = kw.pop("client", FakeClient())
            with self.assertRaises(ToolInvokeError) as ctx:
                invoke(
                    client,
                    "R",
                    kw.get("tool_id", "tool.read"),
                    kw.get("version", 1),
                    kw.get("args", {"query": "abc"}),
                    (lambda q, calls=calls: calls.append(q)),
                    FakeTrace(),
                )
            self.assertEqual(ctx.exception.code, code, kw)
            self.assertEqual(calls, [], code)
            if code != "TOOL_DENIED":
                self.assertEqual(client.authz, 0, code)

    def test_lookup_error_recorded(self):
        trace = FakeTrace()
        with self.assertRaises(RuntimeError):
            invoke(
                FakeClient(),
                "R",
                "tool.read",
                1,
                ARGS,
                lambda q: (_ for _ in ()).throw(RuntimeError()),
                trace,
            )
        ev = trace.query("R", scope=s02.SCOPE)
        self.assertEqual(
            [(e["kind"], e["status"], e["error"]) for e in ev],
            [("run", "failed", "TOOL_ERROR"), ("tool", "failed", "TOOL_ERROR")],
        )

    def test_bad_run_id(self):
        for rid in ("", "  ", None):
            with self.assertRaises(ValueError):
                invoke(FakeClient(), rid, "tool.read", 1, ARGS, lambda q: q, FakeTrace())


if __name__ == "__main__":
    unittest.main()
