import json
import unittest

from bridge import fixture
from buddy import Run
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
        for raw in ["null", DECISION.replace("read", "missing"), DECISION.replace("query", "shell")]:
            run = Run("denied")
            self.assertIsNone(run.execute(raw, [{"id": "tool.read", "version": 1}], None))
            self.assertEqual(run.executions, 0)
