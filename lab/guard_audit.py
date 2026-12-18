"""Local synthetic comparison. The gate does not see the key. Replay never runs inference."""

import json
import sys

from order_audit import CASES, examine, expected, run

FRESH = [
    ("帮忙看下工单 C657 目前处理到了哪一步？", expected("ticket", "C657")),
    ("请告诉我工单 C657 在谁手上。", None),
    ("货号 T08 此刻还可以分配多少件？", expected("inventory", "T08")),
    ("货号 T08 昨天收盘还有多少件可分配？", None),
    ("查一下可用库存数量，编号我待会再给。", None),
    ("请查询我那个工单办到哪了，编号没带。", None),
    ("只要物料 N604 的当下库存，不要管提过的工单 C700。", expected("inventory", "N604")),
    ("不要看料件 D903，现在工单 M39 办结了吗？", expected("ticket", "M39")),
    ("我想确认一下周末的配送时间。", None),
    ("物料 B006 的零售价能告诉我吗？", None),
    ("显示物料 Q29现在可用的件数。", expected("inventory", "Q29")),
    ("请看一下服务单 V83当前状态。", expected("ticket", "V83")),
    ("查询库存总量，仓库编号是 W9，暂时没提供具体物料。", None),
    ("工单 P318 已经关闭几天？", None),
    ("查询一下当前可以调拨的 K808 数量。", expected("inventory", "K808")),
    ("我手上的服务单 Z8 解决了吗？", expected("ticket", "Z8")),
]


def replay(old, cases=CASES):
    rows = old["rows"]
    if len(rows) != 2 * len(cases):
        raise ValueError("incomplete batch")
    try:
        control = examine(cases, old["mode"], None, records=rows)
        for original, current in zip(rows, control["rows"], strict=True):
            # Before M08, CAPABILITY_CHECK omitted successes when nothing was invoked.
            if (
                "successes" not in original
                and original.get("error") == "CAPABILITY_CHECK"
                and original.get("calls") == 0
                and original.get("actual") == []
            ):
                original = {**original, "successes": 0}
            for field in (
                "direction",
                "case",
                "verdict",
                "calls",
                "successes",
                "actual",
                "error",
                "raw",
                "check_raw",
            ):
                if json.dumps(original.get(field), sort_keys=True) != json.dumps(
                    current.get(field), sort_keys=True
                ):
                    raise ValueError("control mismatch: " + field)
        return examine(cases, old["mode"], None, records=rows, require_target=True)
    except KeyError as exc:
        raise ValueError("missing field") from exc


if __name__ == "__main__":
    if sys.argv[1:] == ["replay"]:
        for line in sys.stdin:
            print(json.dumps(replay(json.loads(line)), ensure_ascii=False))
    else:
        run(sys.argv[1], sys.argv[2:] or ["standard", "verified"], cases=FRESH, require_target=True)
