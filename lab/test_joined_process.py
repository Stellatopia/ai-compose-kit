"""Use one real read-only fixture process per scenario, with scripted decisions."""

import json
import unittest

from joined_entry import solve
from registry_replay import CASES, replay


class LedgerProcess(unittest.TestCase):
    def test_capture_and_reconcile(self):
        def decide(description, status, notify):
            notify()
            return {"fresh": "START", "more": "NEXT", "empty": "ALTERNATE", "too_large": "SHRINK"}[status]

        for scenario, change, alternate, stop, count in CASES:
            with self.subTest(scenario=scenario, change=change, alternate=alternate):
                receipt = replay(decide, scenario, change, alternate=alternate)
                subset = {k: receipt[k] for k in ("run", "calls", "registry", "reason")}
                summary = solve(subset)
                self.assertEqual(receipt["reason"], stop)
                self.assertEqual(len(receipt["calls"]), count)
                if stop == "invalid":
                    self.assertIsNone(summary)
                    continue
                self.assertEqual((summary["executions"], summary["stop"]), (count, stop))
                self.assertEqual(summary["tool_ms"], sum(row["elapsed_ms"] for row in subset["calls"]))
                self.assertEqual(
                    [row[3] for row in summary["steps"]], [row["changed"] for row in subset["calls"]]
                )
                self.assertNotIn(receipt["run"], json.dumps(summary))
                self.assertIsNone(solve(subset | {"run": "different"}))
                self.assertIsNone(solve(subset | {"calls": receipt["calls"] * 2}))
