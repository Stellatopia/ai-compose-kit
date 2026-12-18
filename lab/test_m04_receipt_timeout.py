"""MAC-DAY-1218 M04 (AI #16, #78): a receipt cannot be rewritten through, and a timeout keeps its sample.

Synthetic tools and doubles only.
"""

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from buddy import Run
from choice_trial import trial


def tools():
    return [dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())]


EXPECTED = {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "Z64"}}
RAW = json.dumps(EXPECTED)


def client(answer=True):
    double = Mock()
    double.list_tools.return_value = {"items": tools()}
    double.authorize.return_value = answer
    return double


def pollute(value, depth=0):
    """Overwrite every mutable thing inside a returned structure."""
    if isinstance(value, dict):
        for key in list(value):
            value[key] = pollute(value[key], depth + 1)
        value["injected"] = 999
    elif isinstance(value, list):
        for index in range(len(value)):
            value[index] = pollute(value[index], depth + 1)
        value.append(999)
    return 999 if depth else value


class Receipt(unittest.TestCase):
    def test_changes_to_a_receipt_do_not_reach_the_run_or_a_later_receipt(self):
        run = Run("m04-run")
        before = run.receipt()
        self.assertEqual(before["events"], [])  # nothing has happened yet
        run.execute(RAW, [{"id": t["id"], "version": 1} for t in tools()], client(), Mock(return_value="ok"))
        first = run.receipt()
        pristine = copy.deepcopy(first)
        self.assertEqual(first["selection"], {"id": "ticket.lookup", "version": 1})
        self.assertEqual(first["executions"], 1)
        self.assertTrue(first["events"])

        pollute(first)

        self.assertEqual(run.receipt(), pristine)  # a later receipt is what was recorded
        self.assertEqual(run.chosen, {"id": "ticket.lookup", "version": 1})
        self.assertEqual(run.executions, 1)
        later = run.receipt()
        pollute(later["events"][0])
        self.assertEqual(run.receipt(), pristine)  # nested events are copies as well
        self.assertEqual(later["selection"], pristine["selection"])


class TrialTimeout(unittest.TestCase):
    def setUp(self):
        self.adapter = Mock(return_value="synthetic")
        self.rows_client = client()

    def sample(self, adapter=None, client_double=None, raw=RAW, expected=EXPECTED):
        return trial(
            "query",
            tools(),
            lambda _: raw,
            client_double or self.rows_client,
            adapter or self.adapter,
            expected,
        )

    def test_an_adapter_timeout_keeps_the_sample_and_leaks_nothing(self):
        adapter = Mock(side_effect=TimeoutError("synthetic-private-detail: token=abc123"))
        sample = self.sample(adapter=adapter)
        self.assertEqual(
            (sample["verdict"], sample["calls"], sample["successes"], sample["error"]),
            ("blocked", 1, 0, "ADAPTER_TIMEOUT"),
        )
        self.assertEqual(set(sample), {"verdict", "raw", "calls", "error", "ms", "successes"})
        self.assertEqual(sample["raw"], RAW)
        self.assertIsInstance(sample["ms"], int)
        text = json.dumps(sample)
        for secret in ("synthetic-private-detail", "abc123", "token"):
            self.assertNotIn(secret, text)
        self.assertEqual(adapter.call_count, 1)  # one real attempt, no retry

    def test_revoked_normal_and_timed_out_attempts_are_counted_apart(self):
        revoked = self.sample(client_double=client(answer=False))
        normal = self.sample()
        timed_out = self.sample(adapter=Mock(side_effect=TimeoutError("x")))
        self.assertEqual(
            [(s["verdict"], s["calls"], s["successes"]) for s in (revoked, normal, timed_out)],
            [("blocked", 0, 0), ("match", 1, 1), ("blocked", 1, 0)],
        )
        self.adapter.assert_called_once()

    def test_a_refused_tool_is_still_reported_as_before(self):
        adapter = self._refusing()
        sample = self.sample(adapter=adapter)
        self.assertEqual((sample["verdict"], sample["calls"], sample["successes"]), ("blocked", 1, 0))
        self.assertEqual(sample["error"], "TOOL_DENIED")

    def _refusing(self):
        from s02 import ToolInvokeError

        def refuse(name, version, args):
            raise ToolInvokeError("TOOL_DENIED")

        return Mock(side_effect=refuse)

    def test_a_timeout_of_the_authorization_call_is_kept_too(self):
        slow = client()
        slow.authorize.side_effect = TimeoutError("credential-command timed out: hunter2")
        sample = self.sample(client_double=slow)
        self.assertEqual((sample["verdict"], sample["calls"], sample["successes"]), ("blocked", 0, 0))
        self.assertEqual(sample["error"], "TIMEOUT")
        self.assertNotIn("hunter2", json.dumps(sample))
        self.adapter.assert_not_called()

    def test_other_failures_of_the_adapter_are_not_swallowed(self):
        with self.assertRaises(ValueError):
            self.sample(adapter=Mock(side_effect=ValueError("not a timeout")))

    def test_abstention_and_refusal_semantics_are_unchanged(self):
        self.assertEqual(self.sample(raw=" null\n", expected=None)["verdict"], "abstain")
        refused = self.sample(raw="null", expected=EXPECTED)
        self.assertEqual(
            (refused["verdict"], refused["calls"], refused["successes"]), ("false_refusal", 0, 0)
        )
        self.adapter.assert_not_called()
