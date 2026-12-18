"""An owner-supplied list of stock lots. Each read is scoped to the approved inventory SKU."""

import json
import re
from time import monotonic
from uuid import uuid4

from page_transition import next_state, start
from run_stats import ObservedClient, measured, ms
from s02 import ToolInvokeError, authorize_request, event_ids

TOOL = "inventory.lookup"
CODE = re.compile("[A-Z][0-9]{1,8}")


def schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS lots(region TEXT, sku TEXT, lot TEXT, quantity INTEGER,
            revision INTEGER NOT NULL, PRIMARY KEY(region,sku,lot));
        CREATE TABLE IF NOT EXISTS page_reads(run TEXT, step TEXT, PRIMARY KEY(run,step));
    """)


def put(db, region, sku, lot, n):
    schema(db)
    if not all(CODE.fullmatch(i) for i in (region, sku, lot)) or not re.fullmatch("[0-9]{1,10}", n):
        raise ValueError("invalid lot")
    with db:
        db.execute(
            "INSERT INTO lots VALUES (?,?,?,?,1) ON CONFLICT(region,sku,lot) DO UPDATE SET "
            "quantity=excluded.quantity,revision=revision+1",
            (region, sku, lot, int(n)),
        )
    return {"saved": lot}


def snapshot(db, region, skus):
    return [
        db.execute(
            "SELECT count(*),coalesce(sum(revision),0) FROM lots WHERE region=? AND sku=?", (region, sku)
        ).fetchone()
        for sku in skus
    ]


def read(db, rid, step, region, state, min_qty):
    with db:
        db.execute("INSERT INTO page_reads VALUES (?,?)", (rid, step))
        limit = state["limit"]
        if limit > 2:
            return "too_large", None, None
        rows = db.execute(
            "SELECT lot,quantity FROM lots WHERE region=? AND sku=? AND lot>? ORDER BY lot LIMIT ?",
            (region, state["sku"], state["cursor"] or "", limit + 1),
        ).fetchall()
        for lot, qty in rows[:limit]:
            if qty >= min_qty:
                return "found", None, {"sku": state["sku"], "lot": lot, "quantity": qty, "region": region}
        if len(rows) > limit:
            return "more", rows[limit - 1][0], None
        return "empty", None, None


def run(db, opts, client, region, sku, minimum, other, model, candidates, digest):
    schema(db)
    if (
        opts.library
        or len(other) > 1
        or sku in other
        or not all(CODE.fullmatch(c) for c in [region, sku, *other])
        or not re.fullmatch("[0-9]{1,10}", minimum)
        or not 1 <= opts.limit <= 8
        or not 1 <= opts.budget <= 12
    ):
        raise ValueError("invalid scope")
    rid = opts.run or uuid4().hex
    event_ids(rid)
    fp = digest(
        ["lots", client.port, client.capability, region, sku, minimum, other, opts.limit, opts.budget]
    )
    receipt = {"run": rid, "model": "Qwen3-1.7B-Q8_0", "status": "pending", "calls": 0, "steps": []}

    def current():
        return digest(snapshot(db, region, [sku, *other]))

    with db:
        created = db.execute(
            "INSERT OR IGNORE INTO runs(id,fingerprint,receipt) VALUES (?,?,?)",
            (rid, fp, json.dumps(receipt)),
        ).rowcount
    if not created:
        prior, data, ptr = db.execute(
            "SELECT fingerprint,receipt,pointer FROM runs WHERE id=?", (rid,)
        ).fetchone()
        if prior != fp:
            raise ToolInvokeError("RUN_CONFLICT")
        saved = json.loads(data)
        if saved["status"] == "pending":
            raise ToolInvokeError("INCOMPLETE_RUN")
        result = None
        if ptr:
            p = json.loads(ptr)
            if not client.authorize(TOOL, saved["version"]) or p["hash"] != current():
                raise ToolInvokeError("RESULT_DENIED")
            result = p["result"]
            if not client.authorize(TOOL, saved["version"]):
                raise ToolInvokeError("RESULT_DENIED")
        return saved | {"replayed": True, "result": result}
    state = start(sku, opts.limit)
    offered = {}
    feedback = "fresh"
    parent = None
    result = pointer = None
    clock = monotonic()
    receipt.update(cost=None, usage=None, proposed=0)
    client = ObservedClient(client, receipt)
    try:
        available = [t for t in candidates(client) if t["id"] == TOOL]
        if len(available) != 1 or available[0].get("attributes", {}).get("warehouse") != region:
            raise ToolInvokeError("TOOL_DENIED")
        tool = available[0]
        version = receipt["version"] = tool["version"]
        stamp = current()
        for pos in range(opts.budget):
            key = event_ids(rid, str(pos))[1]
            step = {
                "attempt": pos + 1,
                "call_id": key,
                "parent": parent,
                "feedback": feedback,
                "limit": state["limit"],
                "authorized": False,
                "started_ms": round(1000 * (monotonic() - clock)),
            }
            step["gap_ms"] = step["started_ms"] - receipt["steps"][-1]["finished_ms"] if pos else None
            receipt["steps"].append(step)
            message = "Fresh request" if feedback == "fresh" else "Last tool response: " + feedback
            decision = measured(step, model, opts.model, "查询指定物料的可用数量. " + message, pages=True)
            action = decision.strip()

            if action != state["expected"]:
                raise ToolInvokeError("INVALID_ACTION")
            receipt["proposed"] += 1
            step["action"] = action
            if stamp != current():
                raise ToolInvokeError("DATA_CHANGED")
            mark = monotonic()
            authorize_request(client, TOOL, version, {"sku": state["sku"]})
            step.update(authorized=True, authorization_ms=round(1000 * (monotonic() - mark)))
            mark = monotonic()
            step["tool_started_ms"] = ms(clock)
            feedback, cursor, result = read(db, rid, key, region, state, int(minimum))
            step.update(result=feedback, tool_ms=round(1000 * (monotonic() - mark)))
            step["finished_ms"] = ms(clock)
            parent = key
            stop, state = next_state(
                state,
                "large" if feedback == "too_large" else feedback,
                cursor,
                other[0] if other else None,
                opts.limit,
                offered,
            )
            if stop:
                receipt["status"] = stop
                break
        else:
            receipt["status"] = "budget"
        if stamp != current() or not client.authorize(TOOL, version):
            raise ToolInvokeError("RESULT_DENIED")
        pointer = json.dumps({"hash": stamp, "result": result})
    except Exception as exc:  # noqa: BLE001 - isolate adapter failures and expose only their category
        result = None
        receipt.update(
            status="blocked", error=exc.code if isinstance(exc, ToolInvokeError) else type(exc).__name__
        )
    if receipt["steps"]:
        receipt["steps"][-1].setdefault("finished_ms", ms(clock))
    receipt["calls"] = db.execute("SELECT COUNT(*) FROM page_reads WHERE run=?", (rid,)).fetchone()[0]
    receipt["elapsed_ms"] = round(1000 * (monotonic() - clock))
    with db:
        db.execute("UPDATE runs SET receipt=?,pointer=? WHERE id=?", (json.dumps(receipt), pointer, rid))
    return receipt | {"result": result}
