"""Independent order controls for the opt-in choice experiment."""

import json
import unittest
from pathlib import Path

import choice_metrics
import order_pairs
from order_audit import examine


class Orders(unittest.TestCase):
    def test_fixtures(self):
        data = json.loads(Path(__file__).with_name("order_vectors.json").read_text())
        for module in (order_pairs, choice_metrics):
            for x, y in data[module.__name__]:
                self.assertEqual(module.solve(x), y)

    def test_invented_null_is_not_an_abstention(self):
        for raw, correct in [('{"id":"null","version":1,"args":{}}', 0), ("null", 1)]:
            report = examine([("unknown", None)], "compact", lambda _, raw=raw: raw)
            self.assertEqual(report["forward"]["correct"], correct)
            self.assertEqual(report["reverse"]["invalid"], 1 - correct)
            self.assertEqual(report["reverse"]["calls"], 0)

    def test_observer_never_prevents_a_wrong_call(self):
        reply = '{"id":"inventory.lookup","version":1,"args":{"sku":"Q41"}}'
        values = iter([reply, "null"])
        report = examine([("unknown", None)], "standard", lambda _: next(values))
        self.assertEqual(report["forward"]["wrong"], 1)
        self.assertEqual(report["changes"], {"proposal": [1], "execution": [1], "verdict": [1]})
