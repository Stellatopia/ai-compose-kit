"""#77 synthetic subprocess. No model input, database or network access."""

import json
import sys
import time
from pathlib import Path


def serve(folder, scenario, run_id, call_id, sku, region, cursor, size):
    if sku not in ("R77", "R88") or region != "EU" or scenario not in ("pages", "direct", "empty"):
        raise ValueError("scope")
    status, rows, next_cursor = _page(scenario, sku, cursor, size)
    with (Path(folder) / f"{call_id}.json").open("x") as file:
        json.dump(
            {
                "run_id": run_id,
                "sku": sku,
                "call_id": call_id,
                "region": region,
                "cursor": cursor,
                "limit": size,
                "outcome": [status, len(rows), next_cursor is not None],
            },
            file,
        )
    return status, rows, next_cursor


def _page(scenario, sku, cursor, size):
    if scenario == "pages":
        if size > 2:
            return "too_large", [], None
        if cursor is None:
            time.sleep(0.025)
            return "ok", ["private-record"], "page_B"
    if scenario == "empty" and sku == "R77":
        return "ok", [], None
    return "ok", ["target"], None


if __name__ == "__main__":
    print(json.dumps(serve(*json.load(sys.stdin))))
