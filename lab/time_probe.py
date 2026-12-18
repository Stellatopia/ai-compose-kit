"""Frozen local follow-up. Compare identical model proposals in both catalog orders."""

import json
import sys

from attribute_compare import compare
from order_audit import expected, run

CASES = [
    ("麻烦查看一下物料 R504 上个季度还有几件可调拨。", None),
    ("查一下 P731 目前的库存，不要查上个月的。", expected("inventory", "P731")),
    ("想知道货号 N309 今天的价格和库存，不是昨天的。", None),
    ("请确认货号 W725 昨天与今天的库存差额。", None),
    ("查一下工单 B841 目前处理状态。", expected("ticket", "B841")),
    ("库里零件 H502 现在能分配的数量是多少？", expected("inventory", "H502")),
    ("我想看库存，但物料编号没带在身上。", None),
    ("工单 D440 现在是由谁负责？", None),
]

if __name__ == "__main__":
    if sys.argv[1] == "replay":
        for line in sys.stdin:
            print(json.dumps(compare(CASES, json.loads(line))))
    else:
        run(sys.argv[1], ["standard"], cases=CASES, require_target=True)
