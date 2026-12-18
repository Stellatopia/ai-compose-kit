"""The host validates the model proposal before the counted read."""

import unittest

from offer_entry import solve


class HostBinding(unittest.TestCase):
    def test_one_observed_read_then_invalid_arguments(self):
        cursor = "read next / change scope"
        scope = {
            "region": "EU",
            "primary": "R77",
            "alternate": None,
            "limit": 17,
            "budget": 3,
            "turns": [["START", True, "more", cursor]],
        }
        job = {
            "version": 4,
            "current": 4,
            "authorized": True,
            "cancelled": False,
            "scenario": scope,
            "decision": "NEXT",
            "proposal": {"region": "EU", "sku": "R77", "limit": 17, "cursor": cursor},
        }
        seen = []

        def execute(x):
            out = solve(x)
            if out and out["call"] is not None:
                seen.append(out["call"])
            return out["stop"]

        self.assertEqual(execute(job), "execute")
        for patch, why in [
            ({"proposal": job["proposal"] | {"region": "US"}}, "invalid"),
            ({"current": 5}, "stale"),
            ({"cancelled": True}, "cancelled"),
            ({"authorized": False}, "denied"),
        ]:
            self.assertEqual(execute(job | patch), why)
        self.assertEqual(seen, [[2, "EU", "R77", 17, cursor]])

    def test_gate_before_counted_reader(self):
        """A denied or malformed proposal must create no second receipt."""
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        reader = Path(__file__).resolve().parents[1] / "tests" / "counted_reader.py"
        for failure in ("widen", "stale", "revoked", "cancel", "ok"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                prior = []
                scenario = {
                    "region": "EU",
                    "primary": "R77",
                    "alternate": None,
                    "limit": 4,
                    "budget": 3,
                    "turns": prior,
                }
                cursor = None
                status = None
                for index, decision in enumerate(["START", "SHRINK", "NEXT"], 1):
                    fault = failure if index == 2 else None
                    args = {
                        "region": "US" if fault == "widen" else "EU",
                        "sku": "R77",
                        "limit": 4 if index == 1 else 2,
                        "cursor": cursor,
                    }
                    checked = solve(
                        {
                            "scenario": scenario,
                            "decision": decision,
                            "proposal": args,
                            "version": 7,
                            "current": 8 if fault == "stale" else 7,
                            "authorized": fault != "revoked",
                            "cancelled": fault == "cancel",
                        }
                    )
                    if checked["call"] is None:
                        self.assertEqual(
                            checked["stop"],
                            {
                                "widen": "invalid",
                                "stale": "stale",
                                "revoked": "denied",
                                "cancel": "cancelled",
                            }[failure],
                        )
                        break
                    ordinal, region, sku, size, token = checked["call"]
                    out = subprocess.check_output(
                        [sys.executable, "-I", str(reader)],
                        text=True,
                        input=json.dumps([folder, "pages", "run", ordinal, sku, region, token, size]),
                        timeout=8,
                    )
                    status, rows, cursor = json.loads(out)
                    feedback = "large" if status == "too_large" else "more" if cursor else "found"
                    prior.append([decision, True, feedback, cursor])
                logged = [json.loads(p.read_text()) for p in sorted(Path(folder).glob("*.json"))]
                self.assertEqual([row["call_id"] for row in logged], [1, 2, 3] if failure == "ok" else [1])
                if failure == "ok":
                    self.assertIn("target", rows)
