"""Validate the ordered output of registry_replay.py and emit safe measurements."""

import json
import sys

from joined_entry import solve
from joined_step import solve as check_steps
from registry_audit import solve as check_registry
from registry_replay import CASES


def check(records):
    seen = set()
    summaries = []
    for expected, receipt in zip(CASES, records, strict=True):
        scenario, change, _, stop, count = expected
        run = receipt["run"]
        if (receipt["scenario"], receipt["change"], receipt["reason"]) != (scenario, change, stop):
            raise ValueError("scenario drift")
        if (
            receipt["ok"] is not True
            or not isinstance(run, str)
            or not run.strip()
            or run in seen
            or receipt["trace"]["run_id"] != run
            or type(receipt["trace"]["executions"]) is not int
            or receipt["trace"]["executions"] != count
            or len(receipt["calls"]) != count
            or receipt["hit"] is not (stop == "done")
        ):
            raise ValueError("missing or repeated evidence")
        seen.add(run)
        summary = solve({k: receipt[k] for k in ("run", "calls", "registry", "reason")})
        if stop == "invalid":
            # A rejected choice has no Registry request for that step.
            steps = check_steps(run, receipt["calls"])
            if (
                summary is not None
                or not steps
                or steps[-1][4] != "empty"
                or not check_registry([receipt["registry"], [s[0] for s in steps], "done"])
            ):
                raise ValueError("unauthorized read or unexpected summary")
        elif not summary or summary["executions"] != count or summary["stop"] != stop:
            raise ValueError("ledger mismatch")
        summaries.append(
            {"scenario": scenario, "change": change, "reason": stop, "reads": count, "summary": summary}
        )
    return summaries


if __name__ == "__main__":
    print(json.dumps(check(json.loads(line) for line in sys.stdin)))
