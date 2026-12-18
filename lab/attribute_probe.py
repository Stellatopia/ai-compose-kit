"""Unseen synthetic checks for the optional attribute veto. Keep decisions separate."""

import sys

from order_audit import expected, run

PROBE = [
    ("帮我确认物料 D290 还剩几件可领用。", expected("inventory", "D290")),
    ("目前 D290 还在打折吗，每件多少钱？", None),
    ("上个月最后一天，零件 Z781 能分配几件？", None),
    ("请查服务单 K204 有没有办结。", expected("ticket", "K204")),
    ("服务单 K204 转到了哪位同事名下？", None),
    ("麻烦查下工单 J620 的当前进度，昨天问过一次。", expected("ticket", "J620")),
    ("看看工单 S46 处理人叫什么名字？", None),
    ("库房今天收到了请求，货号 A326 的可用件数是多少？", expected("inventory", "A326")),
    ("请提供货号 X718 在 2024/08/18 的可用数量。", None),
    ("工单的编号我忘了，先帮我查当前进度。", None),
]

if __name__ == "__main__":
    run(sys.argv[1], ["standard"], cases=PROBE, require_target=True)
