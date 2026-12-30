"""Offline API tests for ai_compose_kit.web_evidence; no network, model or storage."""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_compose_kit.web_evidence import (
    PHASE_PERMISSION,
    PHASE_RECEIPT,
    PHASE_TRANSPORT,
    WEB_EVIDENCE_VERSION,
    WEB_SEARCH_TOOL,
    ExtraToolRequestRejected,
    WebSearchDenied,
    WebSearchPermission,
    guard_tool_request,
    web_search,
)

QUERY = "甲公司 2025 年报"
PDF_URL = "https://issuer.example/report.pdf"
NEWS_URL = "https://news.example/earnings"
SEARCH_INPUT = {"search_query": QUERY}
SEARCH_PAYLOAD = [
    {"title": "甲 2025 年报", "link": PDF_URL, "content": "2025 年度报告 PDF 原文", "refer": "ref-1"},
    {"title": "甲 2025 业绩报道", "link": NEWS_URL, "content": "2025 年业绩摘要报道", "refer": "ref-2"},
]


def encode_output(payload, *, levels=2):
    output = payload
    for _ in range(levels):
        output = json.dumps(output, ensure_ascii=False)
    return output


def build_event(tool, state_input, payload=None, *, output=None, status="completed"):
    state = {"status": status, "input": copy.deepcopy(state_input)}
    if output is not None:
        state["output"] = output
    elif payload is not None:
        state["output"] = encode_output(payload)
    return {"type": "tool_use", "part": {"tool": tool, "state": state}}


def search_event(payload=SEARCH_PAYLOAD, **overrides):
    return build_event(WEB_SEARCH_TOOL, SEARCH_INPUT, payload, **overrides)


def make_transport(event, calls):
    def transport(tool, tool_input):
        calls.append((tool, dict(tool_input)))
        return event

    return transport


def permission(**overrides):
    base = {"web_search_allowed": True, "allowed_tools": frozenset({WEB_SEARCH_TOOL}), "query": QUERY}
    base.update(overrides)
    return WebSearchPermission(**base)


def test_version_and_importable_path():
    assert WEB_EVIDENCE_VERSION
    assert WEB_SEARCH_TOOL == "webSearchPrime_web_search_prime"


def test_successful_search_returns_candidates_once_with_no_read_pages():
    calls: list = []
    result = web_search(permission(), make_transport(search_event(), calls))

    assert result.ok is True
    assert result.failure_phase is None
    assert result.read_pages == ()
    assert result.search_calls == 1
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]
    assert result.candidates == (
        {"title": "甲 2025 年报", "link": PDF_URL, "summary": "2025 年度报告 PDF 原文", "refer": "ref-1"},
        {"title": "甲 2025 业绩报道", "link": NEWS_URL, "summary": "2025 年业绩摘要报道", "refer": "ref-2"},
    )


def test_permission_revoked_fails_closed_before_any_call():
    calls: list = []
    result = web_search(permission(web_search_allowed=False), make_transport(search_event(), calls))

    assert result.ok is False
    assert result.failure_phase == PHASE_PERMISSION
    assert result.search_calls == 0
    assert calls == []
    assert result.candidates == ()


def test_search_tool_missing_from_allowed_set_is_denied_before_dispatch():
    calls: list = []
    result = web_search(
        permission(allowed_tools=frozenset({"other_tool"})), make_transport(search_event(), calls)
    )

    assert result.ok is False and result.failure_phase == PHASE_PERMISSION and result.search_calls == 0
    assert calls == []


def test_empty_hit_list_is_success_and_distinct_from_failure():
    empty = web_search(permission(), make_transport(search_event([]), []))
    failed = web_search(permission(), make_transport(search_event(status="error"), []))

    assert empty.ok is True and empty.candidates == () and empty.failure_phase is None
    assert failed.ok is False and failed.candidates == () and failed.failure_phase == PHASE_RECEIPT
    assert empty != failed


def test_tool_error_receipt_is_failure_despite_process_exit_zero():
    result = web_search(permission(), make_transport(search_event(status="error"), []))
    assert result.ok is False and result.failure_phase == PHASE_RECEIPT and result.search_calls == 1


def test_bad_receipt_does_not_trust_model_claimed_text():
    event = search_event()
    model_noise = {
        "text": "工具已完成，已找到并读取 https://issuer.example/report.pdf 的 2025 年报。",
        "role": "assistant",
    }
    event.update(copy.deepcopy(model_noise))
    event["part"].update(copy.deepcopy(model_noise))
    event["part"]["state"]["error"] = "ignored"
    result = web_search(permission(), make_transport(event, []))

    assert result.ok is False and result.candidates == () and result.failure_phase == PHASE_RECEIPT


def test_transport_failure_returns_explicit_phase_with_exactly_one_call():
    calls: list = []

    def transport(tool, tool_input):
        calls.append((tool, dict(tool_input)))
        raise TimeoutError("transport timed out")

    result = web_search(permission(), transport)

    assert result.ok is False and result.failure_phase == PHASE_TRANSPORT
    assert result.search_calls == 1 and result.candidates == ()
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]

    os_calls: list = []

    def os_transport(tool, tool_input):
        os_calls.append((tool, dict(tool_input)))
        raise OSError("connection refused")

    os_result = web_search(permission(), os_transport)
    assert os_result.ok is False and os_result.failure_phase == PHASE_TRANSPORT
    assert os_result.search_calls == 1 and os_calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]


def test_completed_status_with_error_is_not_trusted():
    event = search_event()
    event["part"]["state"]["error"] = "search backend failed"
    result = web_search(permission(), make_transport(event, []))
    assert result.ok is False and result.candidates == () and result.failure_phase == PHASE_RECEIPT


def test_receipt_query_mismatch_is_rejected():
    result = web_search(
        permission(),
        make_transport(build_event(WEB_SEARCH_TOOL, {"search_query": "乙公司年报"}, SEARCH_PAYLOAD), []),
    )
    assert result.ok is False and result.failure_phase == PHASE_RECEIPT


def test_reader_tool_request_rejected_before_dispatch_while_legitimate_search_is_kept():
    calls: list = []
    result = web_search(permission(), make_transport(search_event(), calls))

    assert result.ok is True and result.candidates
    reader_attempts = [
        ("webReader_webReader", {"url": PDF_URL}),
        ("some_other_tool", {}),
        (WEB_SEARCH_TOOL, {"search_query": "第二题的查询"}),
    ]
    for tool, tool_input in reader_attempts:
        try:
            guard_tool_request(permission(), tool, tool_input)
            raise AssertionError(f"expected rejection for {tool}")
        except ExtraToolRequestRejected:
            pass
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]


def test_guard_allows_only_the_single_authorized_search_request():
    guard_tool_request(permission(), WEB_SEARCH_TOOL, SEARCH_INPUT)
    with_type_confusion = [
        (WEB_SEARCH_TOOL, {"search_query": 123}),
        (WEB_SEARCH_TOOL, {"search_query": QUERY, "extra": 1}),
        (WEB_SEARCH_TOOL, None),
        (None, SEARCH_INPUT),
    ]
    for tool, tool_input in with_type_confusion:
        try:
            guard_tool_request(permission(), tool, tool_input)
            raise AssertionError("expected rejection")
        except ExtraToolRequestRejected:
            pass


def test_guard_consumes_single_use_budget_second_identical_request_rejected():
    p = permission()
    guard_tool_request(p, WEB_SEARCH_TOOL, SEARCH_INPUT)
    for _ in range(2):
        try:
            guard_tool_request(p, WEB_SEARCH_TOOL, SEARCH_INPUT)
            raise AssertionError("expected rejection for second identical search request")
        except ExtraToolRequestRejected:
            pass


def test_web_search_then_direct_guard_same_query_is_rejected_pre_dispatch():
    calls: list = []
    p = permission()
    result = web_search(p, make_transport(search_event(), calls))
    assert result.ok is True and calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]
    try:
        guard_tool_request(p, WEB_SEARCH_TOOL, SEARCH_INPUT)
        raise AssertionError("expected rejection after search already dispatched")
    except ExtraToolRequestRejected:
        pass
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]


def test_second_web_search_on_consumed_permission_rejected_with_zero_calls():
    calls: list = []
    p = permission()
    first = web_search(p, make_transport(search_event(), calls))
    second = web_search(p, make_transport(search_event(), calls))

    assert first.ok is True
    assert second.ok is False and second.failure_phase == PHASE_PERMISSION
    assert second.search_calls == 0 and second.candidates == ()
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]


def test_failed_search_consumes_budget_no_retry_on_same_permission():
    calls: list = []

    def transport(tool, tool_input):
        calls.append((tool, dict(tool_input)))
        raise TimeoutError("transport timed out")

    p = permission()
    first = web_search(p, transport)
    second = web_search(p, make_transport(search_event(), calls))

    assert first.ok is False and first.failure_phase == PHASE_TRANSPORT
    assert second.ok is False and second.failure_phase == PHASE_PERMISSION
    assert second.search_calls == 0
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)]


def test_revoked_permission_rejected_by_guard_before_dispatch():
    for p in (
        permission(web_search_allowed=False),
        permission(allowed_tools=frozenset({"other_tool"})),
    ):
        calls: list = []
        try:
            guard_tool_request(p, WEB_SEARCH_TOOL, SEARCH_INPUT)
            raise AssertionError("expected rejection for revoked permission")
        except ExtraToolRequestRejected:
            pass
        assert calls == []


def test_fresh_permission_per_question_each_gets_one_legal_search():
    calls: list = []
    events = iter([search_event(), search_event()])
    results = [web_search(permission(), make_transport(next(events), calls)) for _ in range(2)]

    assert all(r.ok is True for r in results)
    assert len(results[0].candidates) == 2 and len(results[1].candidates) == 2
    assert calls == [(WEB_SEARCH_TOOL, SEARCH_INPUT)] * 2


def test_guard_rejects_second_tool_and_extra_params_before_first_legal_search():
    p = permission()
    rejected = [
        ("webReader_webReader", {"url": PDF_URL}),
        ("webFetch", {"url": NEWS_URL}),
        (WEB_SEARCH_TOOL, {"search_query": QUERY, "extra": 1}),
        (WEB_SEARCH_TOOL, {"search_query": "另一题的查询"}),
    ]
    for tool, tool_input in rejected:
        try:
            guard_tool_request(p, tool, tool_input)
            raise AssertionError(f"expected rejection for {tool} {tool_input}")
        except ExtraToolRequestRejected:
            pass
    # Rejections did not consume this question's budget.
    guard_tool_request(p, WEB_SEARCH_TOOL, SEARCH_INPUT)


def test_malformed_permission_configuration_fails_closed():
    for overrides in ({"query": ""}, {"query": "   "}, {"query": None}):
        try:
            permission(**overrides)
            raise AssertionError(f"expected denial for {overrides}")
        except WebSearchDenied:
            pass
    for tools in ("webSearchPrime_web_search_prime", {"webSearchPrime_web_search_prime": 1}, [123]):
        try:
            permission(allowed_tools=tools)
            raise AssertionError(f"expected denial for {tools}")
        except WebSearchDenied:
            pass
    for allowed in ("false", 1, None, [], "yes"):
        try:
            permission(web_search_allowed=allowed)
            raise AssertionError(f"expected denial for non-bool {allowed!r}")
        except WebSearchDenied:
            pass
