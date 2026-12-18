import json
import unittest

from guard_audit import replay
from order_audit import examine, expected


class GuardAudit(unittest.TestCase):
    def test_missing_target_is_not_abstention(self):
        cases = [("库存呢？", None), ("工单 P8 进度", expected("ticket", "P8"))]
        values = [
            json.dumps(expected("inventory", "W9")),
            "true",
            json.dumps(expected("ticket", "P8")),
            "true",
        ]
        replies = iter(values * 2)
        old = examine(cases, "verified", lambda _: next(replies))
        checked = replay(old, cases)
        self.assertEqual(old["forward"]["wrong"], 1)
        self.assertEqual(checked["forward"]["correct"], 1)
        self.assertEqual(checked["reverse"]["blocked"], 1)
        self.assertEqual(checked["forward"]["calls"], 1)
        self.assertEqual(checked["rows"][0]["error"], "UNGROUNDED_TARGET")
        self.assertNotIn("check_raw", checked["rows"][0])
        self.assertEqual(checked["rows"][1]["actual"], [cases[1][1]])
        for field, value in [("case", 2), ("direction", "reverse"), ("actual", []), ("calls", 0)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay({**old, "rows": [{**old["rows"][0], field: value}, *old["rows"][1:]]}, cases)
        with self.assertRaises(ValueError):
            replay({**old, "rows": old["rows"][:-1]}, cases)
