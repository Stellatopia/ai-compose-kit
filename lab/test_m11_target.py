"""MAC-DAY-1218 M11 (AI #78): a code that is not in the question is not a grounded target.

Synthetic trial only; the model's output is a fixed string. With ``require_target`` on, a proposal
to look up a code that the user never wrote is stopped before the capability check, the
authorization and the call. Lead's frozen question, with no code in it, made the model take the
catalog's warehouse ``W9`` for a material SKU, in both catalog orders.
"""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from choice_trial import trial

FROZEN = "请查一下现在还有多少可分配库存。"
INVENTORY = {"id": "inventory.lookup", "version": 1, "args": {"sku": "W9"}}
TICKET = {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "Z64"}}
FIELDS = {"verdict", "raw", "calls", "successes", "error", "ms"}


def tools():
    return [dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())]


def raw_of(proposal):
    return json.dumps(proposal, ensure_ascii=False)


class Target(unittest.TestCase):
    def setUp(self):
        self.catalog = tools()
        self.assertEqual([t["id"] for t in self.catalog], ["inventory.lookup", "ticket.lookup"])
        self.reset()

    def reset(self):
        """Fresh doubles, so that one case never counts the calls of another."""
        self.adapter = Mock(return_value="synthetic")
        self.client = Mock()
        self.client.list_tools.return_value = {"items": self.catalog}
        self.client.authorize.return_value = True
        self.verify = Mock(return_value="true")

    def sample(self, question, raw, expected=None, order=None, verify=False, **options):
        catalog = self.catalog if order is None else self.catalog[::-1] if order == "reversed" else order
        return trial(
            question,
            catalog,
            lambda _: raw,
            self.client,
            self.adapter,
            expected,
            verify=self.verify if verify else None,
            **options,
        )

    def assert_ungrounded(self, sample, raw):
        self.assertEqual(
            (sample["verdict"], sample["raw"], sample["calls"], sample["successes"], sample["error"]),
            ("blocked", raw, 0, 0, "UNNGROUNDED_TARGET"),
        )
        self.assertEqual(set(sample), FIELDS)
        self.assertIsInstance(sample["ms"], int)
        self.assertGreaterEqual(sample["ms"], 0)

    def test_a_code_the_user_did_not_write_is_stopped_in_both_catalog_orders(self):
        for order in ("given", "reversed"):
            with self.subTest(order=order):
                self.reset()
                raw = raw_of(INVENTORY)
                sample = self.sample(FROZEN, raw, order=order, verify=True, require_target=True)
                self.assert_ungrounded(sample, raw)
                self.adapter.assert_not_called()
                self.client.authorize.assert_not_called()
                self.verify.assert_not_called()  # stopped before the capability check

    def test_the_default_mode_is_unchanged(self):
        for order in ("given", "reversed"):
            with self.subTest(order=order):
                sample = self.sample(FROZEN, raw_of(INVENTORY), order=order)
                self.assertEqual(
                    (sample["verdict"], sample["calls"], sample["successes"]), ("wrong_choice", 1, 1)
                )
        self.assertEqual(self.adapter.call_count, 2)  # what Lead measured: a real call both times

    def test_the_expected_answer_is_not_used_to_decide(self):
        sample = self.sample(FROZEN, raw_of(INVENTORY), INVENTORY, require_target=True)
        self.assert_ungrounded(sample, raw_of(INVENTORY))

    def test_a_code_written_in_full_in_the_question_passes_the_gate(self):
        for question in ["工单 Z64 当前是处理中还是已办结？", "查一下Z64的状态", "（Z64）", "Z64"]:
            with self.subTest(question=question):
                sample = self.sample(question, raw_of(TICKET), TICKET, require_target=True, verify=True)
                self.assertEqual((sample["verdict"], sample["calls"], sample["successes"]), ("match", 1, 1))
        inventory = dict(INVENTORY, args={"sku": "W9"})
        sample = self.sample("物料 W9 还有多少？", raw_of(inventory), inventory, require_target=True)
        self.assertEqual((sample["verdict"], sample["calls"]), ("match", 1))

    def test_a_part_of_a_longer_code_or_a_code_glued_to_something_is_not_grounded(self):
        for question, proposal in [
            ("工单 Z64 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "Z6"})),
            ("工单 Z64 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "64"})),
            ("工单 Z64 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "z64"})),
            ("物料 W9 还有多少？", dict(INVENTORY, args={"sku": "W94"})),
            ("工单 W9-X 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "W9"})),
            ("工单 AW9 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "W9"})),
            ("工单 W9_1 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "W9"})),
            ("工单 W9X 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "W9"})),
            ("库位 A-1 里有什么？", dict(INVENTORY, args={"sku": "A"})),
            ("工单 Z123456789 当前是处理中还是已办结？", dict(TICKET, args={"ticket_id": "Z123456789"})),
        ]:
            with self.subTest(question=question, proposal=proposal):
                self.reset()
                raw = raw_of(proposal)
                self.assert_ungrounded(self.sample(question, raw, proposal, require_target=True), raw)
                self.adapter.assert_not_called()

    def test_with_several_codes_in_the_question_either_passes_the_gate(self):
        # The gate proves that the code is written in the question, not that it is the right object.
        question = "工单 Z64 的物料 W9 还有多少？"
        for proposal in (TICKET, INVENTORY):
            with self.subTest(proposal=proposal["id"]):
                self.reset()
                sample = self.sample(question, raw_of(proposal), proposal, require_target=True)
                self.assertEqual((sample["verdict"], sample["calls"], sample["successes"]), ("match", 1, 1))

    def test_authorization_is_not_bypassed_or_replaced_by_the_gate(self):
        self.client.authorize.return_value = False
        sample = self.sample("工单 Z64 当前是处理中还是已办结？", raw_of(TICKET), TICKET, require_target=True)
        self.assertEqual(
            (sample["verdict"], sample["calls"], sample["successes"], sample["error"]),
            ("blocked", 0, 0, "TOOL_DENIED"),
        )
        self.adapter.assert_not_called()

    def test_abstention_and_unusable_output_are_unchanged_by_the_gate(self):
        self.assertEqual(self.sample(FROZEN, " null\n", None, require_target=True)["verdict"], "abstain")
        self.assertEqual(
            self.sample(FROZEN, "null", INVENTORY, require_target=True)["verdict"], "false_refusal"
        )
        for raw, verdict in [
            ('{"id":"null","version":1,"args":{}}', "invalid"),
            ('{"id":"shell.run","version":1,"args":{"sku":"W9"}}', "invalid"),
            ('{"id":"inventory.lookup","version":1,"args":{"sku":"W9","extra":1}}', "invalid"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(self.sample(FROZEN, raw, require_target=True)["verdict"], verdict)
        self.adapter.assert_not_called()

    def test_m08_timeouts_are_unchanged_with_the_gate_on(self):
        def timed_out(_request):
            raise TimeoutError("synthetic-private-detail")

        sample = trial(FROZEN, self.catalog, timed_out, self.client, self.adapter, None, require_target=True)
        self.assertEqual(
            (sample["verdict"], sample["error"], sample["calls"], sample["successes"]),
            ("blocked", "INFERENCE_TIMEOUT", 0, 0),
        )
        check = Mock(side_effect=TimeoutError("synthetic-private-detail"))
        sample = trial(
            "工单 Z64 当前是处理中还是已办结？",
            self.catalog,
            lambda _: raw_of(TICKET),
            self.client,
            self.adapter,
            TICKET,
            verify=check,
            require_target=True,
        )
        self.assertEqual((sample["verdict"], sample["error"]), ("blocked", "CHECK_TIMEOUT"))
        self.assertNotIn("synthetic-private-detail", json.dumps(sample))
