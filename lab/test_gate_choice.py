"""#78 Host checks an independent capability verdict before any synthetic call."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from choice_trial import trial


class CheckChoice(unittest.TestCase):
    def setUp(self):
        self.tools = [
            dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())
        ]
        self.client = Mock()
        self.client.list_tools.return_value = {"items": self.tools}
        self.client.authorize.return_value = True
        self.adapter = Mock(return_value="synthetic")
        self.pick = {"id": "inventory.lookup", "version": 1, "args": {"sku": "D74"}}

    def check(
        self, raw, review, expected=None, question="工单 K12 涉及物料 D74，想确认 D74 昨天能分配多少件。"
    ):
        return trial(
            question,
            self.tools,
            lambda _: raw,
            self.client,
            self.adapter,
            expected,
            compact=True,
            verify=review,
        )

    def test_blocked_never_scores_as_null(self):
        for answer in ("false", "yes", "true.", "TRUE", "1", True, "null", "true\u00a0"):
            with self.subTest(answer=answer):
                result = self.check(json.dumps(self.pick), Mock(return_value=answer))
                self.assertEqual((result["verdict"], result["calls"]), ("blocked", 0))
        self.adapter.assert_not_called()
        self.client.authorize.assert_not_called()

    def test_skip_bad_and_null(self):
        review = Mock()
        for raw, verdict in [("null", "abstain"), ('{"id":"null","args":{},"version":1}', "invalid")]:
            self.assertEqual(self.check(raw, review)["verdict"], verdict)
        review.assert_not_called()
        self.adapter.assert_not_called()

    def test_recheck_authority_and_never_pass_oracle(self):
        review = Mock(return_value="true\n")
        q = "D74 现在还剩多少件？"
        raw = json.dumps(self.pick)
        result = self.check(raw, review, self.pick, q)
        self.assertEqual((result["verdict"], result["calls"]), ("match", 1))
        self.client.authorize.return_value = False
        denied = self.check(raw, review, None, q)
        self.assertEqual((denied["verdict"], denied["calls"]), ("blocked", 0))
        self.assertEqual(review.call_args_list[0], review.call_args_list[1])
        self.adapter.assert_called_once()
