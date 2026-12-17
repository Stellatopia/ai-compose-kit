import json
import unittest

from s01 import selection


class Select(unittest.TestCase):
    def test_only_discovered(self):
        row = {"id": "tool.read", "version": 1}
        rows = [{"id": "ticket.lookup", "version": 1}, row]
        d = dict(row, args={"query": "Aster"})
        self.assertEqual(selection(json.dumps(d), rows), d)
        self.assertIsNone(selection(json.dumps(d), []))
        for change in [
            {"version": True},
            {"version": 2},
            {"id": "tool.other"},
            {"args": {"shell": "x"}},
            {"extra": 0},
        ]:
            self.assertIsNone(selection(json.dumps({**d, **change}), rows))
        self.assertIsNone(selection("null", rows))
