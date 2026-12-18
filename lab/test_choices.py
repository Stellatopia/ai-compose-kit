"""Protocol checks. The model's judgment is measured separately."""

import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from buddy import Run
from s01 import selection
from s02 import ToolInvokeError

ROWS = [{"id": name + ".lookup", "version": 1} for name in ["inventory", "ticket"]]
ARGS = [{"sku": "R77"}, {"ticket_id": "K88"}]
RESULTS = [{"available": 13}, {"state": "paused"}]


def choice(i):
    return dict(ROWS[i], args=ARGS[i])


class Choices(unittest.TestCase):
    def test_decode(self):
        for rows in [ROWS, ROWS[::-1]]:
            for i in [0, 1, None]:
                with self.subTest(first=rows[0]["id"], target=i):
                    expected = None if i is None else choice(i)
                    self.assertEqual(selection(json.dumps(expected), rows), expected)

    def test_denials(self):
        for case in (4, *range(6, 13)):
            with self.subTest(case=f"AI{case:02d}"):
                client = Mock()
                client.list_tools.return_value = {
                    "items": [dict(row, type=row["id"].split(".")[0]) for row in ROWS]
                }
                client.authorize.return_value = True
                d = choice(0)
                if case == 4:
                    client.authorize.return_value = False
                if case == 6:
                    client.authorize.side_effect = TimeoutError
                if case == 7:
                    client.authorize.return_value = "yes"
                if case == 8:
                    d["id"] = "unknown"
                if case == 9:
                    d["version"] = 2
                if case == 10:
                    d["args"] = {"sku": "R77", "extra": 1}
                if case == 11:
                    d["args"] = {"sku": 77}
                if case == 12:
                    d = [d, choice(1)]
                run = Run(str(uuid4()))
                adapter = Mock()
                try:
                    self.assertIsNone(run.execute(json.dumps(d), ROWS, client, adapter))
                except (TimeoutError, ToolInvokeError):
                    pass
                adapter.assert_not_called()
                events = run.receipt()["events"]
                self.assertTrue(events)
                self.assertTrue(all(e["run_id"] == run.run_id and e["status"] == "failed" for e in events))
                self.assertEqual(client.authorize.call_count, int(case <= 7))
