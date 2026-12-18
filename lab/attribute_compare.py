"""Replay identical synthetic model choices with and without an extra denial rule."""

import json
import sys

from attribute_probe import PROBE
from guard_audit import FRESH
from order_audit import examine


def compare(cases, old, *, legacy_veto=False):
    mode = old["mode"]
    if mode not in ("standard", "verified") or len(old["rows"]) != 2 * len(cases):
        raise ValueError("incomplete input")

    def replay(enabled):
        return examine(
            cases,
            mode,
            None,
            require_target=True,
            records=old["rows"],
            veto_attributes=enabled,
            legacy_veto=legacy_veto,
        )

    control = replay(False)
    for before, now in zip(old["rows"], control["rows"], strict=True):
        for key in ("case", "direction", "actual", "calls", "successes", "verdict", "error"):
            if json.dumps(before[key], sort_keys=True) != json.dumps(now[key], sort_keys=True):
                raise ValueError("cannot reproduce the control")

        if before["raw"] != now["raw"] or before.get("check_raw") != now.get("check_raw"):
            raise ValueError("unexpected model output")
    gated = replay(True)
    result = {"mode": mode}
    for direction in ("forward", "reverse"):
        before = {k: v for k, v in control[direction].items() if k != "ms"}
        after = {k: v for k, v in gated[direction].items() if k != "ms"}
        result[direction] = {"before": before, "after": after, "prevented": [], "lost_valid": []}
    for a, b in zip(control["rows"], gated["rows"], strict=True):
        if a["actual"] == b["actual"]:
            continue
        if b["actual"] or b["error"] != "UNSUPPORTED_ATTRIBUTE":
            raise ValueError("veto changed or added a call")
        row = result[a["direction"]]
        row["lost_valid" if a["verdict"] == "match" else "prevented"].append(a["case"])
    return result


if __name__ == "__main__":
    if sys.argv[1:] not in (["new"], ["prior"]):
        raise SystemExit("choose new or prior")
    for line in sys.stdin:
        print(json.dumps(compare(PROBE if sys.argv[1] == "new" else FRESH, json.loads(line))))
