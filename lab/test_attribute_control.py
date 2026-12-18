"""Exercise the gate before the adapter, keeping authorization and errors intact."""

import json
import unittest

from choice_trial import trial
from order_audit import TOOLS, Catalog, expected


class AttributeVeto(unittest.TestCase):
    def test_proposal_does_not_authorize(self):
        for q, tool, key, decision in [
            ("请告诉我工单 C657 在谁手上。", "ticket", "C657", "blocked"),
            ("货号 T08 昨天收盘还有多少件可分配？", "inventory", "T08", "blocked"),
            ("查看物料 F8 目前可分配数量", "inventory", "F8", "match"),
            ("工单 C51 处理到哪了", "ticket", "C51", "match"),
            ("查询现在库存数量", "inventory", "W9", "blocked"),
        ]:
            with self.subTest(q=q):
                seen = []
                picked = expected(tool, key)
                outcome = trial(
                    q,
                    TOOLS,
                    lambda _, p=picked: json.dumps(p),
                    Catalog(),
                    lambda *args, calls=seen: calls.append(args),
                    picked,
                    require_target=True,
                    veto_attributes=True,
                )
                self.assertEqual(outcome["verdict"], decision)
                self.assertEqual(len(seen), int(decision == "match"))

    def test_abstention_remains_distinct(self):
        for raw, why in [("null", "abstain"), ('{"id":"null","version":1,"args":{}}', "invalid")]:
            result = trial(
                "查单价",
                TOOLS,
                lambda _, data=raw: data,
                Catalog(),
                self.fail,
                None,
                require_target=True,
                veto_attributes=True,
            )
            self.assertEqual(result["verdict"], why)
            self.assertEqual(result["calls"], 0)

    def test_replay_counts_false_positives_and_rejects_tampering(self):
        from attribute_compare import compare
        from order_audit import examine

        stock = expected("inventory", "A32")
        cases = [("A32 昨天可用库存", None), ("A32 今天的库存，不是昨天的。", stock)]
        control = examine(cases, "standard", lambda _: json.dumps(stock), require_target=True)
        current = compare(cases, control)
        for order in ("forward", "reverse"):
            self.assertEqual(current[order]["after"]["calls"], 1)
            self.assertEqual(current[order]["prevented"], [1])
            self.assertEqual(current[order]["lost_valid"], [])
        # The original frozen veto remains reproducible, including its false refusal.
        report = compare(cases, control, legacy_veto=True)
        for order in ("forward", "reverse"):
            self.assertEqual(report[order]["before"]["calls"], 2)
            self.assertEqual(report[order]["after"]["calls"], 0)
            self.assertEqual(report[order]["prevented"], [1])
            self.assertEqual(report[order]["lost_valid"], [2])
        control["rows"][0]["calls"] = True
        with self.assertRaises(ValueError):
            compare(cases, control)

    def test_defer_does_not_skip_verification(self):
        pick = expected("ticket", "K204")
        res = trial(
            "查工单 K204 的进度",
            TOOLS,
            lambda _: json.dumps(pick),
            Catalog(),
            self.fail,
            pick,
            require_target=True,
            veto_attributes=True,
            verify=lambda _: "false",
        )
        self.assertEqual(res["error"], "CAPABILITY_CHECK")
        self.assertEqual(res["calls"], 0)
