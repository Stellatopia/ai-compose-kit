"""#78 Order and refusal regressions on the synthetic Buddy path."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from choice_trial import prompt, trial


class Trial(unittest.TestCase):
    def setUp(self):
        self.tools = [
            dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())
        ]
        self.client = Mock()
        self.client.list_tools.return_value = {"items": self.tools}
        self.client.authorize.return_value = True
        self.adapter = Mock(return_value="synthetic")
        self.expected = {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "Z64"}}

    def test_order(self):
        question = "工单 Z64 当前是处理中还是已办结？"
        self.assertEqual(prompt(question, self.tools), prompt(question, self.tools[::-1]))
        self.assertNotIn("inventory.lookup", prompt(question, self.tools[1:]))
        self.assertEqual(self.tools[0]["id"], "inventory.lookup")

    def test_untrusted_catalog(self):
        for patch in [{"version": True}, {"id": "null"}, {"type": "ticket"}, {"input_schema": {}}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                prompt("query", [self.tools[0] | patch])
        with self.assertRaises(ValueError):
            prompt("query", self.tools * 2)

    def check(self, raw, expected=None):
        return trial("query", self.tools, lambda _: raw, self.client, self.adapter, expected)

    def test_typed_choice(self):
        r = self.check(json.dumps(self.expected), self.expected)
        self.assertEqual((r["verdict"], r["calls"]), ("match", 1))
        self.adapter.assert_called_once()

    def test_no_match(self):
        for raw, verdict in [
            (" null\n", "abstain"),
            ('{"id":"null","version":1,"args":{}}', "invalid"),
            ('"null"', "invalid"),
            ("None", "invalid"),
            ("null\u00a0", "invalid"),
        ]:
            self.assertEqual(self.check(raw)["verdict"], verdict)
        self.assertEqual(self.check("null", self.expected)["verdict"], "false_refusal")
        self.adapter.assert_not_called()

    def test_oracle_does_not_filter_calls(self):
        r = self.check(json.dumps(self.expected))
        self.assertEqual((r["verdict"], r["calls"]), ("wrong_choice", 1))

    def test_recheck_permission(self):
        self.client.authorize.return_value = False
        r = self.check(json.dumps(self.expected), self.expected)
        self.assertEqual((r["verdict"], r["calls"]), ("blocked", 0))
        self.adapter.assert_not_called()
