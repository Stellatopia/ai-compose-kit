"""Real adapter counts on synthetic inputs with the current-only inventory veto enabled."""

import json
import unittest

from choice_trial import trial
from order_audit import TOOLS, Catalog, expected


class InventoryScope(unittest.TestCase):
    def test_scope_without_weakening_existing_gates(self):
        pick = expected("inventory", "Z781")
        for question, allowed in (
            ("上个月最后一天，零件 Z781 能分配几件？", False),
            ("Z781 今天的库存，不是昨天的。", True),
            ("Z781 现在的余量，不查上个月的", True),
            ("Z781 本周和上个季度的库存差多少", False),
            ("Z781 今天的价格和库存，不是昨天的", False),
            ("Z781 今天的库存和 2026/11/12 对比，不是昨天的", False),
            ("Z781 今天库存，不是昨天的，再查历史", False),
            ("Z781 今天的库存与过去的差距，不查昨天", False),
            ("Z781 当前数量,不要查上周的?", True),
            ("今天库存，不是昨天的", False),
        ):
            for tools in (TOOLS, list(reversed(TOOLS))):
                with self.subTest(question=question, first=tools[0]["id"]):
                    seen = []
                    outcome = trial(
                        question,
                        tools,
                        lambda _: json.dumps(pick),
                        Catalog(),
                        lambda *args, seen=seen: seen.append(args),
                        pick,
                        require_target=True,
                        veto_attributes=True,
                    )
                    self.assertEqual(outcome["verdict"], "match" if allowed else "blocked")
                    self.assertEqual(outcome["calls"], int(allowed))
                    self.assertEqual(len(seen), int(allowed))

    def test_correction_cannot_skip_verifier(self):
        pick = expected("inventory", "Z781")
        result = trial(
            "Z781 今天库存，不是昨天的",
            TOOLS,
            lambda _: json.dumps(pick),
            Catalog(),
            self.fail,
            pick,
            require_target=True,
            veto_attributes=True,
            verify=lambda _: "false",
        )
        self.assertEqual(result["error"], "CAPABILITY_CHECK")
        self.assertEqual(result["calls"], 0)
