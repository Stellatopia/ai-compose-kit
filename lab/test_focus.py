"""#78 Compare a compact capability prompt without hiding execution mistakes."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from choice_trial import prompt, trial


class Focus(unittest.TestCase):
    def setUp(self):
        self.tools = [
            dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())
        ]

    def test_projection_uses_validated_grants(self):
        def render(tools):
            return prompt("query", tools, compact=True)

        self.assertEqual(render(self.tools), render(self.tools[::-1]))
        only = render(self.tools[:1])
        self.assertIn("inventory.lookup", only)
        self.assertNotIn("ticket.lookup", only)
        self.assertNotIn("warehouse", only)
        self.assertNotIn("W9", only)
        self.assertNotIn("inventory.lookup", render([]))
        with self.assertRaises(ValueError):
            render([self.tools[0] | {"extra": True}])

    def test_compare_after_execution(self):
        client = Mock()
        client.list_tools.return_value = {"items": self.tools}
        client.authorize.return_value = True
        adapter = Mock(return_value="synthetic")
        raw = json.dumps({"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "M27"}})
        expected = {"id": "inventory.lookup", "version": 1, "args": {"sku": "B63"}}
        result = trial("query", self.tools, lambda _: raw, client, adapter, expected, compact=True)
        self.assertEqual((result["verdict"], result["calls"]), ("wrong_choice", 1))
        adapter.assert_called_once()
