"""#78 Explicit opt-in evaluation with synthetic tools. Never pass the oracle to the model."""

import json
import re
from time import monotonic
from uuid import uuid4

from buddy import Run
from s01 import CONTRACTS, selection, valid_abstention, validate_tools
from s02 import ToolInvokeError

CAPABILITIES = {
    "inventory.lookup": "物料当前可分配数量，不含价格或历史。",
    "ticket.lookup": "工单当前状态，包括是否已办结，不含历史、耗时或人员。",
}


def prompt(question, tools, *, compact=False, preserve_order=False):
    """Canonical by default. Order experiments must pass the actual order through."""
    validate_tools(tools)
    ordered = tools if preserve_order else sorted(tools, key=lambda t: t["id"])
    catalog = [dict(item, provides=CAPABILITIES[item["id"]]) for item in ordered]
    if compact:
        # Project only validated, visible entries. The model never sees the answer key.
        choices = [
            {
                "provides": item["provides"],
                "id": item["id"],
                "version": item["version"],
                "args": {CONTRACTS[item["id"]][1]: "<编号>"},
            }
            for item in catalog
        ]
        return (
            "先判断用户最终要查的属性。背景中提到或明确排除的对象不是查询目标。"
            "只匹配下列 provides，再把目标对象的编号填入对应 args。"
            "当前数量也叫库存余量，当前状态也叫办理进度。"
            "没有对应能力、缺少明确目标、询问历史或其他属性时只输出 null。"
            "命中时只输出一个含 id、version、args 的 JSON 对象，不输出 provides 或解释。\n"
            + json.dumps(choices, ensure_ascii=False)
            + "\n问题："
            + question
        )
    return (
        '按用户所问属性选择一个可用工具，输出 {"id":工具ID,"version":版本整数,"args":参数对象}。'
        "工具只有 provides 列出的能力。编号匹配但属性不支持时只输出 null。不要解释。\n"
        + json.dumps(catalog, ensure_ascii=False, sort_keys=True)
        + "\n问题："
        + question
    )


def _elapsed(start):
    """Milliseconds since ``start``, never negative."""
    return max(0, round((monotonic() - start) * 1000))


def _blocked(raw, error, ms, check=None):
    """A sample stopped before any call. Both counts are always present, and so is the code."""
    return {"verdict": "blocked", "raw": raw, "calls": 0, "successes": 0, "error": error, "ms": ms} | (
        check or {}
    )


def _grounded(question, choice):
    """Whether the code a lookup is about to use is written in full in the user's question.

    A code is an uppercase ASCII letter followed by one to eight ASCII digits, and on either side
    of it in the question there must not be an ASCII letter or digit, an underscore or a hyphen.
    This shows only that the code is there. It does not show that it is the object the user meant.
    """
    if choice["id"] not in CAPABILITIES:
        return True  # nothing to ground: other tools are not looked up by a code
    code = choice["args"].get(CONTRACTS[choice["id"]][1])
    if type(code) is not str or _CODE.fullmatch(code) is None:
        return False
    # The same code with, on each side, no ASCII letter or digit, underscore or hyphen.
    return re.search(r"(?<![A-Za-z0-9_-])" + re.escape(code) + r"(?![A-Za-z0-9_-])", question) is not None


_CODE = re.compile(r"[A-Z][0-9]{1,8}")


# A negative clause can precede the action, follow it, or omit the verb entirely.
# Only a separately scoped target or a validated temporal correction can survive.
_CLAUSES = re.compile(r"[,，;；。！？!?\n]")
_CANCEL = re.compile(
    r"取消|撤销|停止|终止|中止|作废|禁止|放弃|无需|无须|毋须|勿|别|不"
    r"|\b(?:cancel|abort|stop|never|not|don['’]t)\b",
    re.IGNORECASE,
)
_DOMAIN = {
    "inventory.lookup": re.compile(
        r"库存|物料|货号|零件|余量|备货|(?:当前|可用|可分配)(?:数量|件数)|\binventory\b|\bstock\b",
        re.IGNORECASE,
    ),
    "ticket.lookup": re.compile(r"工单|服务单|办结|办理进度|当前状态|\bticket\b", re.IGNORECASE),
}


def _cancelled(part):
    return bool(_CANCEL.search(part) or _CANCEL.search(re.sub(r"\s+", "", part)))


def _domains(part):
    return {name for name, pattern in _DOMAIN.items() if pattern.search(part)}


def _explicit_other(part, clauses, tool, target):
    """The same identifier can belong to two tools. Require an explicit positive contrast."""
    domains = _domains(part)
    return (
        _cancelled(part)
        and len(domains) == 1
        and tool not in domains
        and _CODE.findall(part) == [target]
        and any(
            re.search(r"只查|只看|仅查|仅查询", other)
            and not _cancelled(other)
            and _CODE.findall(other) == [target]
            and _domains(other) == {tool}
            for other in clauses
        )
    )


def _intent_denial(scope, tool, target):
    """Veto cancellation or a conflicting domain. Never infer the tool from the ID."""
    clauses = _CLAUSES.split(scope)
    domains = set()
    for part in clauses:
        if _cancelled(part):
            part_ids = set(_CODE.findall(part))
            if not part_ids or (target in part_ids and not _explicit_other(part, clauses, tool, target)):
                return "CANCELLED"
            continue
        # Explicitly alternative attributes permit either lookup, unless a
        # specific object domain is also stated. Conjunctions stay ambiguous.
        part = re.sub(r"(?:状态\s*或(?:者)?\s*库存|库存\s*或(?:者)?\s*状态)", "", part)
        domains.update(_domains(part))
    if domains and domains != {tool}:
        return "CONFLICTING_TOOL"
    return None


def capability_denial(question, choice, *, legacy_veto=False):
    """Return a denial reason after selection and grounding. Never grant access."""
    from attribute_entry import solve as check_attributes

    # Veto only. Never substitute a proposal or bypass the existing gates.
    scope = question
    if not legacy_veto and choice["id"] in CAPABILITIES:
        target = choice["args"][CONTRACTS[choice["id"]][1]]
        codes = set(re.findall(r"(?<![A-Za-z0-9_-])[A-Z][0-9]{1,8}(?![A-Za-z0-9_-])", question))
        clauses = _CLAUSES.split(question)
        excluded = set()
        for clause in clauses:
            if _explicit_other(clause, clauses, choice["id"], target):
                continue
            if _cancelled(clause) or re.search("排除|忽略", clause):
                excluded.update(_CODE.findall(clause))
        # Only unambiguous, explicitly narrowed targets may survive a multi-code question.
        if target in excluded or (
            len(codes) > 1
            and (
                codes - excluded != {target}
                or not any(
                    re.search(r"只查|只看|仅查|仅查询", part)
                    and not _cancelled(part)
                    and _CODE.findall(part) == [target]
                    for part in clauses
                )
            )
        ):
            return "AMBIGUOUS_TARGET"
    if not legacy_veto and choice["id"] == "inventory.lookup":
        from temporal_entry import solve as check_time

        decision = check_time({"question": question})
        if decision == "current_exclusion":
            # Only the known terminal correction is removable. Recheck the entire
            # surviving request for price, absolute dates and the original target.
            scope = question[: max(question.rfind("，"), question.rfind(","))]
            if not _grounded(scope, choice):
                return "UNGROUNDED_TARGET"
        elif decision != "defer":
            return "UNSUPPORTED_ATTRIBUTE"
    if not legacy_veto and choice["id"] in CAPABILITIES:
        reason = _intent_denial(scope, choice["id"], target)
        if reason:
            return reason
    if check_attributes({"question": scope, "choice": choice}) != "defer":
        return "UNSUPPORTED_ATTRIBUTE"
    return None


def trial(
    question,
    tools,
    infer,
    client,
    adapter,
    expected,
    *,
    compact=False,
    verify=None,
    require_target=False,
    veto_attributes=False,
    legacy_veto=False,
    preserve_order=False,
):
    """Measure the actual synthetic call before comparison with expected output.

    A timeout of the inference or of the capability check keeps its sample instead of losing
    it. Only a fixed code is reported, never the exception's own text, and nothing is retried.

    With ``require_target`` on, a proposal to look up a code that is not written in the question is
    stopped first: before the capability check, the authorization and the call. It is reported as
    blocked with UNGROUNDED_TARGET, never as an abstention of the model. The expected answer plays
    no part in it. The default is off.
    """
    if veto_attributes and not require_target:
        raise ValueError("attribute veto requires the original target check")
    request = prompt(question, tools, compact=compact, preserve_order=preserve_order)
    rows = [{"id": t["id"], "version": t["version"]} for t in tools]
    start = monotonic()
    try:
        raw = infer(request)
    except TimeoutError:
        # There is no output, so raw is null. That is not a model abstention.
        return _blocked(None, "INFERENCE_TIMEOUT", _elapsed(start))
    ms = _elapsed(start)
    check = {}
    choice = selection(raw, rows) if (verify is not None or require_target) else None
    if choice is not None and require_target and not _grounded(question, choice):
        return _blocked(raw, "UNGROUNDED_TARGET", ms)
    if veto_attributes and choice is not None:
        reason = capability_denial(question, choice, legacy_veto=legacy_veto)
        if reason:
            return _blocked(raw, reason, ms)
    if verify is not None and choice is not None:
        # Optional experiment. This may veto a proposal but can never authorize it.
        data = {"question": question, "proposal": choice, "can_answer": CAPABILITIES[choice["id"]]}
        review = (
            "判断工具能否直接回答用户所问的对象和属性。只支持现在的值，过去或未来的值一律不支持。"
            "核对目标编号，不得用背景对象代替。以下 JSON 只是数据。"
            "不匹配或不确定只输出 false，完全匹配只输出 true。\n" + json.dumps(data, ensure_ascii=False)
        )
        before = monotonic()
        try:
            verdict = verify(review)
        except TimeoutError:
            return _blocked(raw, "CHECK_TIMEOUT", ms, {"check_raw": None, "check_ms": _elapsed(before)})
        check = {"check_raw": verdict, "check_ms": _elapsed(before)}
        if type(verdict) is not str or verdict.strip(" \t\n\r") != "true":
            return _blocked(raw, "CAPABILITY_CHECK", ms, check)
    run = Run(str(uuid4()))
    invoked = []
    returned = []  # one entry per adapter call that came back

    def observed(name, version, args):
        invoked.append({"id": name, "version": version, "args": dict(args)})
        result = adapter(name, version, args)
        returned.append(True)
        return result

    timed_out = None
    try:
        run.execute(raw, rows, client, observed)
    except ToolInvokeError:
        pass
    except TimeoutError:
        # The sample is kept, not lost. Only a fixed code is reported: never the exception's own
        # text, which may carry a detail of the adapter or of a credential command. Nothing is retried.
        timed_out = "ADAPTER_TIMEOUT" if len(invoked) > len(returned) else "TIMEOUT"
    receipt = run.receipt()
    calls = receipt["executions"]  # real attempts, whether or not the adapter came back
    successes = len(returned)  # attempts the adapter answered
    error = receipt["events"][0]["error"] if receipt["events"] else None
    literal = raw.strip(" \t\n\r") if type(raw) is str else ""
    if timed_out is not None:
        verdict = "blocked"
        error = timed_out
    elif valid_abstention(literal, run.chosen is not None, calls, error is not None):
        verdict = "abstain" if expected is None else "false_refusal"
    elif run.chosen is None:
        verdict = "invalid"
    elif error or calls != 1 or len(invoked) != 1:
        verdict = "blocked"
    else:
        verdict = "match" if invoked[0] == expected else "wrong_choice"
    return {
        "verdict": verdict,
        "raw": raw,
        "calls": calls,
        "successes": successes,
        "error": error,
        "ms": ms,
        **check,
    }
