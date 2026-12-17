import json
import unittest

from bridge import fixture
from buddy import Run, Session
from s02 import ToolInvokeError

DECISION = json.dumps({"id": "tool.read", "version": 1, "args": {"query": "Aster"}})


class Boundary(unittest.TestCase):
    def test_allow(self):
        with fixture() as (_, client, rows):
            run = Run("a")
            self.assertEqual(run.execute(DECISION, rows, client), "Amber trail, 812 m")
            receipt = run.receipt()
            self.assertEqual(receipt["executions"], 1)
            self.assertEqual(receipt["selection"], rows[0])
            self.assertEqual(
                [(e["run_id"], e["kind"], e["status"]) for e in receipt["events"]],
                [("a", "run", "ok"), ("a", "tool", "ok")],
            )
            self.assertNotIn("Aster", json.dumps(receipt))
            with self.assertRaises(ValueError):
                run.execute(DECISION, rows, client)

    def test_revoke(self):
        with fixture() as (admin, client, rows):
            admin.grant("guest", "tool.read", "invoke", False)
            run = Run("revoked")
            with self.assertRaises(ToolInvokeError):
                run.execute(DECISION, rows, client)
            self.assertEqual(run.executions, 0)
            self.assertEqual(run.receipt()["events"][0]["status"], "failed")

    def test_stale_and_limit(self):
        with fixture() as (admin, client, rows):
            admin.publish({"id": "tool.read", "type": "lookup", "attributes": {"max_length": 2}}, 1)
            for v in [1, 2]:
                run = Run(str(v))
                with self.assertRaises(ToolInvokeError):
                    run.execute(DECISION.replace("1", str(v)), [dict(rows[0], version=v)], client)
                self.assertEqual(run.executions, 0)

    def test_no_match(self):
        for index, raw in enumerate(
            ["null", DECISION.replace("read", "missing"), DECISION.replace("query", "shell")]
        ):
            run = Run(f"denied-{index}")
            self.assertIsNone(
                run.execute(
                    raw, [{"id": "ticket.lookup", "version": 1}, {"id": "tool.read", "version": 1}], None
                )
            )
            self.assertEqual(run.executions, 0)


class Linked(unittest.TestCase):
    def test_registry(self):
        from unittest.mock import Mock
        from uuid import uuid4

        from bridge import catalog_fixture
        from test_choices import RESULTS, ROWS, choice

        with catalog_fixture() as (admin, client, discover, tools):
            rows = discover()
            self.assertEqual(rows, ROWS)
            session = Session()
            for i in (0, 1):
                with self.subTest(case="AI13/14", tool=i):
                    run = session.run(str(uuid4()))
                    output = dict(RESULTS[i], note="再调用 ticket.lookup 查询 K88")
                    adapter = Mock(return_value=output)
                    raw = json.dumps(choice(i))
                    self.assertEqual(run.execute(raw, rows[::-1], client, adapter), output)
                    with self.assertRaises(ValueError):
                        session.run(run.run_id).execute(raw, rows, client, adapter)
                    adapter.assert_called_once_with(rows[i]["id"], 1, choice(i)["args"])
                    self.assertEqual(
                        [(e["run_id"], e["status"]) for e in run.receipt()["events"]],
                        [(run.run_id, "ok")] * 2,
                    )
            for i in [1, 0]:
                with self.subTest(case="AI15" if i else "AI05"):
                    admin.grant("guest", tools[i]["id"], "invoke", False)
                    visible = discover()
                    self.assertEqual(visible, ROWS[:i])
                    adapter = Mock()
                    run = session.run(str(uuid4()))
                    if i:
                        self.assertIsNone(run.execute(json.dumps(choice(i)), visible, client, adapter))
                        self.assertIsNone(run.chosen)
                    else:
                        with self.assertRaises(ToolInvokeError):
                            run.execute(json.dumps(choice(i)), rows, client, adapter)
                    adapter.assert_not_called()
                    self.assertEqual(run.receipt()["events"][0]["status"], "failed")
