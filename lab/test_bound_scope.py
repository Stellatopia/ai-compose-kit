"""Constrain current-only synthetic lookups before authorization and I/O."""

import json
import unittest

from bound_trial import experiment
from execution_proof import solve


class BoundScope(unittest.TestCase):
    def test_scope_is_applied_before_binding(self):
        raw = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "T642"}})
        current = "T642 今天的库存，不是昨天的。"
        for question, change, outcome in (
            ("上个月 T642 库存多少？", None, "blocked"),
            ("T642 目前库存和价格，不查昨天", None, "blocked"),
            (current, "revoke", "denied"),
            (current, "version", "drift"),
            (current, None, "executed"),
        ):
            with self.subTest(question=question, change=change):
                result = experiment(question, lambda _: (raw, 0), change=change, reverse=True)
                self.assertEqual(result["outcome"], outcome)
                self.assertEqual(result["calls"], int(outcome == "executed"))
                self.assertEqual(len(result["authorization"]), int(outcome in ("denied", "executed")))
                self.assertEqual(len(result["actions"]), result["calls"])

    def test_blocked_cannot_hide_selection_or_authorization(self):
        selected = ["inventory.lookup", 1]
        self.assertIs(solve(["run", None, [], [], "blocked"]), True)
        self.assertIs(solve(["run", selected, [], [], "blocked"]), False)
        self.assertIs(solve(["run", None, [["run", *selected, True]], [], "blocked"]), False)
        self.assertIs(solve(["run", None, [], [["run", *selected]], "blocked"]), False)
