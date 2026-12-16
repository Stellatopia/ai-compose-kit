import unittest
import json
from s01 import selection


class Select(unittest.TestCase):
    def test_only_discovered(self):
        row = {"id": "tool.read", "version": 1}
        d = dict(row, args={"query": "Aster"})
        self.assertEqual(selection(json.dumps(d), [row]), d)
        self.assertIsNone(selection(json.dumps(d), []))
        for change in [
            dict(version=True),
            dict(version=2),
            dict(id="tool.other"),
            dict(args={"shell": "x"}),
            dict(extra=0),
        ]:
            self.assertIsNone(selection(json.dumps({**d, **change}), [row]))
        self.assertIsNone(selection("null", [row]))
