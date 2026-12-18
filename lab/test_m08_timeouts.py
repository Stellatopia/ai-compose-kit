"""MAC-DAY-1218 M08 (AI #78): a timeout of the inference or of the capability check keeps its sample.

Also the abstention rule of Run: only a string that is ``null`` once JSON whitespace is removed.
Synthetic doubles only; no model is called.
"""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from buddy import Run
from choice_trial import trial

EXPECTED = {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "Z64"}}
RAW = json.dumps(EXPECTED)
SECRET = "synthetic-private-detail: credential=hunter2"
FIELDS = {"verdict", "raw", "calls", "successes", "error", "ms"}


def tools():
    return [dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())]


def timed_out(*_args, **_options):
    raise TimeoutError(SECRET)


class Timeouts(unittest.TestCase):
    def setUp(self):
        self.adapter = Mock(return_value="synthetic")
        self.client = Mock()
        self.client.list_tools.return_value = {"items": tools()}
        self.client.authorize.return_value = True

    def sample(self, infer, verify=None, expected=EXPECTED):
        return trial("query", tools(), infer, self.client, self.adapter, expected, verify=verify)

    def assert_leaks_nothing(self, sample):
        self.assertNotIn(SECRET, json.dumps(sample))
        for part in (SECRET.split(":")[0], "hunter2"):
            self.assertNotIn(part, json.dumps(sample))

    def test_an_inference_timeout_is_kept_with_no_output(self):
        sample = self.sample(timed_out)
        self.assertIsInstance(sample, dict)
        self.assertEqual(
            (sample["verdict"], sample["raw"], sample["calls"], sample["successes"], sample["error"]),
            ("blocked", None, 0, 0, "INFERENCE_TIMEOUT"),
        )
        self.assertEqual(set(sample), FIELDS)
        self.assertIsInstance(sample["ms"], int)
        self.assertGreaterEqual(sample["ms"], 0)
        self.assert_leaks_nothing(sample)
        self.adapter.assert_not_called()
        # No raw output is not a model abstention, whichever answer was expected.
        self.assertEqual(self.sample(timed_out, expected=None)["verdict"], "blocked")

    def test_a_capability_check_timeout_is_kept(self):
        sample = self.sample(lambda _: RAW, verify=timed_out)
        self.assertEqual(
            (sample["verdict"], sample["raw"], sample["calls"], sample["successes"], sample["error"]),
            ("blocked", RAW, 0, 0, "CHECK_TIMEOUT"),
        )
        self.assertEqual(set(sample), FIELDS | {"check_raw", "check_ms"})
        self.assertIsNone(sample["check_raw"])
        self.assertIsInstance(sample["check_ms"], int)
        self.assertGreaterEqual(sample["check_ms"], 0)
        self.assertGreaterEqual(sample["ms"], 0)
        self.assert_leaks_nothing(sample)
        self.adapter.assert_not_called()

    def test_nothing_is_retried(self):
        infer, check = Mock(side_effect=TimeoutError("x")), Mock(side_effect=TimeoutError("x"))
        self.sample(infer)
        self.sample(lambda _: RAW, verify=check)
        self.assertEqual((infer.call_count, check.call_count), (1, 1))

    def test_every_sample_carries_both_counts(self):
        allowed = self.sample(lambda _: RAW, verify=lambda _: "true")
        vetoed = self.sample(lambda _: RAW, verify=lambda _: "false")
        first_step = self.sample(lambda _: "null")
        empty = self.sample(lambda _: '{"id":"null","version":1,"args":{}}')
        adapter = Mock(side_effect=TimeoutError("x"))
        late = trial("query", tools(), lambda _: RAW, self.client, adapter, EXPECTED)
        samples = [allowed, vetoed, first_step, empty, late, self.sample(timed_out)]
        for sample in samples:
            with self.subTest(verdict=sample["verdict"], error=sample["error"]):
                self.assertIn("calls", sample)
                self.assertIn("successes", sample)
        self.assertEqual(
            [(s["verdict"], s["calls"], s["successes"]) for s in samples[:4]],
            [("match", 1, 1), ("blocked", 0, 0), ("false_refusal", 0, 0), ("invalid", 0, 0)],
        )
        self.assertEqual((late["verdict"], late["calls"], late["successes"]), ("blocked", 1, 0))  # M04

    def test_the_capability_check_that_answers_is_reported_as_before(self):
        for answer, verdict in [
            ("true", "match"),
            (" true\n", "match"),
            ("True", "blocked"),
            ("false", "blocked"),
            (None, "blocked"),
        ]:
            with self.subTest(answer=answer):
                sample = self.sample(lambda _: RAW, verify=lambda _request, answer=answer: answer)
                self.assertEqual(sample["verdict"], verdict)
                self.assertEqual(sample["check_raw"], answer)


class Abstention(unittest.TestCase):
    def receipt_for(self, raw):
        client = Mock()
        client.list_tools.return_value = {"items": tools()}
        client.authorize.return_value = True
        adapter = Mock(return_value="synthetic")
        run = Run("m08-run")
        result = run.execute(raw, [{"id": t["id"], "version": 1} for t in tools()], client, adapter)
        receipt = run.receipt()
        return run, result, receipt, adapter

    def test_only_a_bare_null_with_json_whitespace_is_an_abstention(self):
        for raw in ["null", " null ", "\tnull\r\n", "null\t"]:
            with self.subTest(raw=raw):
                run, result, receipt, adapter = self.receipt_for(raw)
                self.assertIsNone(result)
                self.assertEqual(
                    (run.chosen, receipt["executions"], receipt["events"][0]["error"]), (None, 0, None)
                )
                self.assertEqual(receipt["events"][0]["status"], "ok")
                adapter.assert_not_called()

    def test_anything_else_that_merely_contains_null_is_a_bad_selection(self):
        for raw in [
            "null ",  # a no-break space after it
            " null",  # an em space before it
            "null　",
            '"null"',
            "'null'",
            "nulll",
            '{"id":"null","version":1,"args":{}}',  # a tool called null
            '{"id":"ticket.lookup","version":1,"args":{"ticket_id":"null"}}',
            "None",
            "NULL",
            "null false",
        ]:
            with self.subTest(raw=raw):
                run, result, receipt, adapter = self.receipt_for(raw)
                self.assertIsNone(result)
                self.assertEqual((run.chosen, receipt["executions"]), (None, 0))
                self.assertEqual(
                    (receipt["events"][0]["status"], receipt["events"][0]["error"]),
                    ("failed", "BAD_SELECTION"),
                )
                adapter.assert_not_called()

    def test_a_real_call_is_unchanged(self):
        run, result, receipt, adapter = self.receipt_for(RAW)
        self.assertEqual(result, "synthetic")
        self.assertEqual((run.chosen, receipt["executions"]), ({"id": "ticket.lookup", "version": 1}, 1))
        self.assertEqual((receipt["events"][0]["status"], receipt["events"][0]["error"]), ("ok", None))
        adapter.assert_called_once()

    def test_trial_and_run_agree_on_a_null_with_a_trailing_no_break_space(self):
        client = Mock()
        client.list_tools.return_value = {"items": tools()}
        client.authorize.return_value = True
        adapter = Mock(return_value="synthetic")
        sample = trial("query", tools(), lambda _: "null ", client, adapter, None)
        self.assertEqual((sample["verdict"], sample["calls"], sample["successes"]), ("invalid", 0, 0))
        adapter.assert_not_called()
