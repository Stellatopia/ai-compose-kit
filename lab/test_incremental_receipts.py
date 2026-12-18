"""Compare synthetic subprocess evidence to two separately derived projections."""

import json
import unittest

from audit_entry import solve as check_calls
from counted_pages import exercise
from receipt_audit import audit
from retry_entry import solve as check_attempts


class IncrementalReceipts(unittest.TestCase):
    def test_observed_calls_match_authorized_reads(self):
        paths = {
            "pages": [
                ["START", True, "large", None],
                ["SHRINK", True, "more", "page_B"],
                ["NEXT", True, "found", None],
            ],
            "empty": [["START", True, "empty", None], ["ALTERNATE", True, "found", None]],
            "direct": [["START", True, "found", None]],
        }
        for name, path in paths.items():
            for revoke in [None, *range(1, len(path) + 1)]:
                with self.subTest(name=name, revoke=revoke):
                    turns = [row.copy() for row in path]
                    if revoke:
                        turns[revoke - 1][1] = False
                    proposal = iter(turns)
                    actual = exercise(
                        name,
                        lambda _, proposal=proposal: next(proposal)[0],
                        gate="revoked" if revoke else None,
                        at=revoke,
                    )
                    trusted = audit(actual)
                    self.assertEqual(actual["stop"], "revoked" if revoke else "done")
                    events = [e for e in actual["trace"]["events"] if e.get("executed") is True]
                    scenario = {
                        "region": "EU",
                        "primary": "R77",
                        "alternate": "R88" if name == "empty" else None,
                        "limit": 4,
                        "budget": 3,
                        "turns": turns,
                    }
                    observed = []
                    attempts = []
                    for event, row in zip(events, actual["receipts"], strict=True):
                        end = event["at"]
                        start = end - event["previous_ms"]
                        # Version 1 is the pinned fixture contract, not a claim about a live Registry.
                        observed.append(
                            [
                                row["run_id"],
                                row["call_id"],
                                1,
                                row["region"],
                                row["sku"],
                                row["limit"],
                                row["cursor"],
                                start,
                                end,
                            ]
                        )
                        attempts.append([row["call_id"], 1, True, start, end, "ok"])
                    job = {
                        "run": actual["trace"]["run_id"],
                        "scenario": scenario,
                        "observed": observed,
                        "version": 1,
                    }
                    report = check_calls(job)
                    attempt = check_attempts(
                        {"scenario": scenario, "attempts": attempts, "deadline": 60000, "cap": 1}
                    )
                    self.assertEqual(report["stop"], "denied" if revoke else "found")
                    self.assertEqual(attempt["stop"], report["stop"])
                    self.assertEqual(report["count"], len(trusted))
                    self.assertEqual(attempt["started"], len(trusted))
                    self.assertEqual(attempt["elapsed"], sum(row["elapsed_ms"] for row in trusted))
                    self.assertEqual([r[2] for r in report["timeline"]], [r["changed"] for r in trusted])
                    for hidden in ("R77", "R88", "page_B", "private-record", job["run"]):
                        self.assertNotIn(hidden, json.dumps([report, attempt]))
                    if observed:
                        self.assertIsNone(check_calls(job | {"run": "unrelated"}))
                        self.assertIsNone(check_calls(job | {"observed": observed + observed[-1:]}))

    def test_retry_rechecks_access_and_charges_only_started_work(self):
        scenario = {
            "region": "EU",
            "primary": "R77",
            "alternate": None,
            "limit": 4,
            "budget": 3,
            "turns": [["START", True, "more", "page_B"], ["NEXT", True, "found", None]],
        }
        before = [[1, 1, True, 0, 3, "ok"], [2, 1, True, 5, 7, "transient"]]

        def replay(*more):
            return check_attempts(
                {"scenario": scenario, "attempts": before + list(more), "deadline": 15, "cap": 2}
            )

        self.assertIsNone(replay())
        revoked = [2, 2, False, 9, 9, "revoked"]
        self.assertEqual(
            replay(revoked), {"stop": "denied", "started": 2, "completed": 1, "retries": 0, "elapsed": 5}
        )
        self.assertIsNone(replay(revoked, [2, 3, True, 10, 12, "ok"]))
        for outcome, finish, stop, completed, elapsed in [
            ("ok", 13, "found", 2, 9),
            ("ok", 15, "timeout", 1, 11),
            ("ok", 99, "timeout", 1, 11),
            ("transient", 11, "exhausted", 1, 7),
            ("cancelled", 10, "cancelled", 1, 6),
        ]:
            with self.subTest(outcome=outcome, finish=finish):
                self.assertEqual(
                    replay([2, 2, True, 9, finish, outcome]),
                    {
                        "stop": stop,
                        "started": 3,
                        "completed": completed,
                        "retries": 1,
                        "elapsed": elapsed,
                    },
                )
