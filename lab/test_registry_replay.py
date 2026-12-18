import unittest

from read_scope import solve as bind
from registry_audit import solve as reconcile
from registry_replay import CASES, replay


class RegistryReplay(unittest.TestCase):
    def test_scenarios(self):
        def decide(description, status, on_token):
            on_token()
            return {"fresh": "START", "more": "NEXT", "empty": "ALTERNATE", "too_large": "SHRINK"}[status]

        for name, change, alternate, expected, count in CASES:
            with self.subTest(name=name, change=change, alternate=alternate):
                result = replay(decide, name, change, alternate=alternate)
                self.assertEqual(result["reason"], expected)
                self.assertEqual(len(result["calls"]), count)
                self.assertEqual(result["hit"], expected == "done")

    def test_untrusted_proposals_and_execution_counters(self):
        scope = {"region": "EU", "sku": "R77", "alternate": False}
        for bad in ("NEXT", "START ", [], {}, None):
            self.assertIsNone(bind(["fresh", bad, scope]))
        self.assertIsNone(bind(["empty", "ALTERNATE", scope]))
        self.assertIsNone(bind(["empty", "ALTERNATE", dict(scope, alternate=1)]))
        self.assertIsNone(bind(["fresh", "START", dict(scope, region="US")]))
        could_read = [[1, 1, 1, True], [2, 1, 1, False]]
        self.assertTrue(reconcile([could_read, [1], "revoked"]))
        for executed in ([], [1, 2], [1, 1], [True]):
            self.assertFalse(reconcile([could_read, executed, "revoked"]))
