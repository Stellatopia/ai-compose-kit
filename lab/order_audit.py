"""Explicit opt-in, synthetic two-tool choice evaluation. The answer key never enters inference."""

import json
import subprocess
import sys
from pathlib import Path

from choice_metrics import solve as summarize
from choice_trial import trial
from order_pairs import solve as compare
from s01 import selection

TOOLS = [dict(t, version=1) for t in json.loads(Path(__file__).with_name("catalog.json").read_text())]
BASELINE = '只做一次工具选择。按问题匹配一个可用工具，严格输出 JSON 对象 {"id":工具ID,"version":版本整数,"args":参数对象}，没有匹配则只输出 null。禁止解释及 Markdown。可选工具：'


def expected(key, code):
    return {"id": key + ".lookup", "version": 1, "args": {"sku" if key == "inventory" else "ticket_id": code}}


CASES = [
    ("请告诉我物料 D617 此刻的可分配件数。", expected("inventory", "D617")),
    ("物料 D617 每件含税多少钱？", None),
    ("服务单 P402 现在办结了吗？", expected("ticket", "P402")),
    ("经办 P402 的同事叫什么名字？", None),
    ("周四邮局几点下班？", None),
    ("不要查工单 H260。我想知道物料 S703 还能分给客户多少。", expected("inventory", "S703")),
    ("计划里用了物料 F51，只查工单 J905 的办理进度。", expected("ticket", "J905")),
    ("物料 A613 上周一的库存余量是多少？", None),
    ("请查一下现在还有多少可分配库存。", None),
    ("工单 V907 总共耗了多少分钟？", None),
    ("备货用的 C547 现在库存余量是多少？", expected("inventory", "C547")),
    ("看一下服务单 U103 目前处于什么状态。", expected("ticket", "U103")),
]


class Catalog:
    def list_tools(self, kind):
        return {"items": [t for t in TOOLS if t["type"] == kind]}

    def authorize(self, name, version):
        return any(name == t["id"] and version == t["version"] for t in TOOLS)


def code(value):
    return json.dumps(value, sort_keys=True) if value is not None else None


def examine(
    cases, mode, infer, *, require_target=False, records=None, veto_attributes=False, legacy_veto=False
):
    if mode not in ("baseline", "standard", "compact", "verified"):
        raise ValueError("variant")
    report = {"mode": mode, "rows": []}
    pairs = []
    for direction, tools in (("forward", TOOLS), ("reverse", TOOLS[::-1])):
        metrics = []
        proposals = []
        for n, (question, oracle) in enumerate(cases, 1):
            called = []
            if records is not None:
                row = records[len(report["rows"])]

                def recorded(_, row=row):
                    return row["raw"]

                def review(_, row=row):
                    return row["check_raw"]

            else:
                recorded = review = infer

            def adapter(name, version, args, seen=called):
                seen.append({"id": name, "version": version, "args": args})
                return "synthetic"

            def ask(prompt, question=question, tools=tools, recorded=recorded):
                if mode == "baseline":
                    prompt = BASELINE + json.dumps(tools, ensure_ascii=False) + "\n问题：" + question
                return recorded(prompt)

            outcome = trial(
                question,
                tools,
                ask,
                Catalog(),
                adapter,
                oracle,
                compact=mode in ("compact", "verified"),
                verify=review if mode == "verified" else None,
                require_target=require_target,
                preserve_order=True,
                veto_attributes=veto_attributes,
                legacy_veto=legacy_veto,
            )
            if len(called) != outcome["calls"]:
                raise ValueError("adapter count")
            successes = outcome.get("successes", 0)
            if successes != len(called):
                raise ValueError("unexpected adapter failure")
            raw = outcome["raw"]
            picked = selection(raw, [{"id": t["id"], "version": 1} for t in tools])
            proposal = code(picked) or ("abstain" if raw.strip(" \t\r\n") == "null" else "invalid:" + raw)
            proposals.append([n, outcome["verdict"], proposal, code(called[0]) if called else None])
            ms = outcome["ms"] + outcome.get("check_ms", 0)
            metrics.append([n, outcome["verdict"], len(called), successes, ms])
            report["rows"].append(dict(case=n, direction=direction, actual=called, **outcome))
        report[direction] = summarize(metrics)
        if report[direction] is None:
            raise ValueError("invalid batch")
        pairs.append(proposals)
    report["changes"] = compare(pairs)
    if report["changes"] is None:
        raise ValueError("invalid pairs")
    return report


def run(path, modes, *, cases=CASES, require_target=False):
    with subprocess.Popen(
        ["node", str(Path(__file__).with_name("choice.mjs")), path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as engine:
        try:
            if not json.loads(engine.stdout.readline())["ready"]:
                raise RuntimeError("model not ready")

            def infer(prompt):
                print(json.dumps({"prompt": prompt}), file=engine.stdin, flush=True)
                message = json.loads(engine.stdout.readline())
                if message.get("token"):
                    message = json.loads(engine.stdout.readline())
                return message["raw"]

            for mode in modes:
                result = examine(cases, mode, infer, require_target=require_target)
                print(json.dumps(result, ensure_ascii=False), flush=True)
        finally:
            engine.stdin.close()
            engine.wait(timeout=30)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2:] or ("baseline", "standard", "compact", "verified"))
