"""Restricted #78 discovery snapshots must not disclose out-of-contract fields."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from choice_trial import prompt, trial


class ScopedPrompt(unittest.TestCase):
    def setUp(self):
        self.tools = [
            dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())
        ]
        self.choice = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "T45"}})

    def test_unexpected_metadata_never_reaches_inference(self):
        item = self.tools[0]
        for patch in [
            {"private": "synthetic"},
            {"attributes": {"warehouse": "W9", "extra": "synthetic"}},
            {"attributes": {"queue": "Q4"}},
            {"attributes": {"warehouse": "not-a-code"}},
            {"description": {"detail": "synthetic"}},
            {"input_schema": item["input_schema"] | {"extra": "synthetic"}},
        ]:
            infer = Mock(return_value="null")
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    trial("query", [item | patch], infer, Mock(), Mock(), None)
                infer.assert_not_called()

    def test_scope_removal_is_not_a_grant(self):
        for tools in ([], self.tools[1:]):
            self.assertNotIn("inventory.lookup", prompt("query", tools))
            client, adapter = Mock(), Mock()
            r = trial("query", tools, lambda _: self.choice, client, adapter, None)
            self.assertEqual((r["verdict"], r["calls"]), ("invalid", 0))
            client.authorize.assert_not_called()
            adapter.assert_not_called()

    def test_version_change_and_withdrawal(self):
        for newer in ([], [self.tools[0] | {"version": 2}]):
            client, adapter = Mock(), Mock()
            client.list_tools.return_value = {"items": newer}
            client.authorize.return_value = True
            r = trial("query", self.tools[:1], lambda _: self.choice, client, adapter, None)
            self.assertEqual((r["verdict"], r["calls"]), ("blocked", 0))
            adapter.assert_not_called()
