"""AI #77 separate Registry and execution observations, only synthetic inputs."""

import json
import unittest
from pathlib import Path

import definition_pin
import execution_proof
from bound_trial import experiment


class BoundTrial(unittest.TestCase):
    def test_real_http(self):
        for kind, tool, arg, code in [
            ("inventory", "inventory.lookup", "sku", "N82"),
            ("ticket", "ticket.lookup", "ticket_id", "C7"),
        ]:
            choice = json.dumps({"id": tool, "version": 1, "args": {arg: code}})
            for change, expected in [
                (None, "executed"),
                ("revoke", "denied"),
                ("version", "drift"),
                ("attribute", "drift"),
            ]:
                with self.subTest(kind=kind, change=change):
                    report = experiment(
                        "状态或库存 " + code,
                        lambda _, choice=choice: (choice, 1),
                        change=change,
                        reverse=kind == "ticket",
                    )
                    self.assertEqual(report["outcome"], expected)
                    self.assertEqual(report["calls"], int(change is None))
                    self.assertEqual(len(report["authorization"]), int(change in (None, "revoke")))
                    self.assertNotIn(code, json.dumps(report))

    def test_zero_execution(self):
        for text, outcome in [
            ("null", "abstain"),
            ('{"id":"null","args":{},"version":1}', "invalid"),
            ('{"id":"ticket.lookup","version":1,"args":{"sku":"N82"}}', "invalid"),
            ('{"id":"ticket.lookup","version":1,"args":{"ticket_id":"Z1"}}', "invalid"),
        ]:
            with self.subTest(raw=text):
                r = experiment("N82 价格", lambda _, text=text: (text, 0))
                self.assertEqual((r["outcome"], r["actions"], r["authorization"]), (outcome, [], []))

    def test_vectors(self):
        data = json.loads(Path(__file__).with_name("binding_vectors.json").read_text())
        for m in (definition_pin, execution_proof):
            for x, v in data[m.__name__]:
                self.assertIs(m.solve(x), v)
