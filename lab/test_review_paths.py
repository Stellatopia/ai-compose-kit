import json
import unittest
from unittest.mock import Mock

from buddy import Run
from choice_trial import prompt, trial
from order_audit import TOOLS, Catalog, expected
from s01 import discover
from s02 import ToolInvokeError
from test_s01 import MANIFEST, FakeClient


class ReviewPaths(unittest.TestCase):
    def test_order_sent(self):
        for compact in (True, False):
            self.assertNotEqual(
                prompt("库存", TOOLS, compact=compact, preserve_order=True),
                prompt("库存", TOOLS[::-1], compact=compact, preserve_order=True),
            )

    def test_exclusion(self):
        for text, code, ok in [
            ("不要查 S1 库存，只查 S2 的库存", "S1", False),
            ("不要查 S1 库存，只查 S2 的库存", "S2", True),
            ("S1 和 S2 库存", "S1", False),
            ("不要查 S1 库存", "S1", False),
            ("背景 S1，请查 S2 库存", "S1", False),
            ("不要查 S1，别查 S2", "S2", False),
        ]:
            pick = expected("inventory", code)
            adapter = Mock(return_value=7)
            result = trial(
                text,
                TOOLS,
                lambda _, pick=pick: json.dumps(pick),
                Catalog(),
                adapter,
                pick,
                require_target=True,
                veto_attributes=True,
            )
            self.assertEqual(result["calls"], int(ok))
            if ok:
                adapter.assert_called_once_with("inventory.lookup", 1, {"sku": code})

    def test_invalid_definition(self):
        for patch in ({"attributes": {"warehouse": None}}, {"input_schema": {}}):
            client = Mock()
            row = next(t for t in TOOLS if t["id"] == "inventory.lookup")
            client.list_tools.return_value = {"items": [row | patch]}
            client.authorize.return_value = True
            adapter = Mock(return_value=7)
            with self.assertRaises(ToolInvokeError):
                Run("unsafe").execute(
                    json.dumps(expected("inventory", "S1")),
                    [{"id": "inventory.lookup", "version": 1}],
                    client,
                    adapter,
                )
            client.authorize.assert_not_called()
            adapter.assert_not_called()

    def test_duplicate(self):
        for versions in ((1, 2), (2, 1), (1, 1)):
            client = FakeClient([{"id": "tool.read", "type": "lookup", "version": v} for v in versions])
            self.assertEqual(discover(client, "lookup", MANIFEST, ["skill.summarize"]), [])
            self.assertEqual(client.calls, [])
