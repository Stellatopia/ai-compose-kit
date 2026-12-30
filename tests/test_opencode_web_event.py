"""Offline contract tests for decoding OpenCode web tool receipts."""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.opencode_web_event import (
    WEB_READER_TOOL,
    WEB_SEARCH_TOOL,
    parse_event,
)

SEARCH_INPUT = {"search_query": "甲年报"}
READ_URL = "https://news.example/a"
READ_INPUT = {"url": READ_URL}
PDF_URL = "https://issuer.example/report.pdf"
SEARCH_PAYLOAD = [
    {
        "title": "甲 2025 年报",
        "link": PDF_URL,
        "content": "2025 年度报告 PDF 原文",
        "refer": "ref-1",
    },
    {
        "title": "甲 2025 业绩报道",
        "link": READ_URL,
        "content": "2025 年业绩摘要报道",
        "refer": "ref-2",
    },
]
READ_PAYLOAD = {
    "url": READ_URL,
    "title": "甲 2024 业绩报道",
    "content": "正文只提及 2024 年数据，且没有任何链接。",
    "metadata": {"source": "synthetic-fixture"},
}


def encode_output(payload, *, levels=2):
    output = payload
    for _ in range(levels):
        output = json.dumps(output, ensure_ascii=False)
    return output


def build_event(tool, state_input, payload=None, *, output=None, status="completed"):
    state = {
        "status": status,
        "input": copy.deepcopy(state_input),
    }
    if output is not None:
        state["output"] = output
    elif payload is not None:
        state["output"] = encode_output(payload)
    return {"type": "tool_use", "part": {"tool": tool, "state": state}}


def search_event(payload=SEARCH_PAYLOAD, **overrides):
    return build_event(WEB_SEARCH_TOOL, SEARCH_INPUT, payload, **overrides)


def read_event(payload=READ_PAYLOAD, **overrides):
    return build_event(WEB_READER_TOOL, READ_INPUT, payload, **overrides)


def test_two_independent_success_events_preserve_search_candidates_and_read_page():
    search = search_event()
    read = read_event()

    search_result = parse_event(search, WEB_SEARCH_TOOL, SEARCH_INPUT)
    read_result = parse_event(read, WEB_READER_TOOL, READ_INPUT)

    assert search_result == {
        "kind": "search",
        "hits": [
            {
                "title": "甲 2025 年报",
                "link": PDF_URL,
                "content": "2025 年度报告 PDF 原文",
                "refer": "ref-1",
            },
            {
                "title": "甲 2025 业绩报道",
                "link": READ_URL,
                "content": "2025 年业绩摘要报道",
                "refer": "ref-2",
            },
        ],
    }
    assert list(search_result["hits"][0]) == ["title", "link", "content", "refer"]
    assert [hit["link"] for hit in search_result["hits"]] == [PDF_URL, READ_URL]
    assert [hit["content"] for hit in search_result["hits"]] == [
        "2025 年度报告 PDF 原文",
        "2025 年业绩摘要报道",
    ]
    assert read_result["url"] == READ_URL != PDF_URL
    assert read_result["kind"] == "read" and search_result["kind"] == "search"

    assert read_result == {
        "kind": "read",
        "url": READ_URL,
        "title": "甲 2024 业绩报道",
        "content": "正文只提及 2024 年数据，且没有任何链接。",
    }
    assert "metadata" not in read_result
    assert "2025" not in read_result["content"]
    assert read_result["content"] != search_result["hits"][1]["content"]


def test_output_is_double_json_encoded_and_input_event_is_not_mutated():
    event = search_event()
    snapshot = copy.deepcopy(event)
    assert isinstance(event["part"]["state"]["output"], str)
    first = json.loads(event["part"]["state"]["output"])
    assert isinstance(first, str)
    assert json.loads(first) == SEARCH_PAYLOAD

    assert parse_event(event, WEB_SEARCH_TOOL, SEARCH_INPUT) is not None
    assert event == snapshot


def test_error_status_rejected_even_with_valid_output():
    event = search_event(status="error")
    assert isinstance(event["part"]["state"]["output"], str)
    assert parse_event(event, WEB_SEARCH_TOOL, SEARCH_INPUT) is None

    read = read_event(status="error")
    assert parse_event(read, WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event(read_event(status="running"), WEB_READER_TOOL, READ_INPUT) is None
    missing_status = read_event()
    del missing_status["part"]["state"]["status"]
    assert parse_event(missing_status, WEB_READER_TOOL, READ_INPUT) is None


def test_read_response_url_must_match_requested_url():
    other_url_payload = {**READ_PAYLOAD, "url": "https://news.example/other"}
    assert parse_event(read_event(other_url_payload), WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event(read_event(), WEB_READER_TOOL, {"url": "https://news.example/other"}) is None
    missing_url = {k: v for k, v in READ_PAYLOAD.items() if k != "url"}
    assert parse_event(read_event(missing_url), WEB_READER_TOOL, READ_INPUT) is None


def test_search_query_and_tool_name_must_match_request():
    other_query = {"search_query": "乙年报"}
    assert parse_event(search_event(), WEB_SEARCH_TOOL, other_query) is None
    assert parse_event(search_event(), WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event(read_event(), WEB_SEARCH_TOOL, SEARCH_INPUT) is None
    assert parse_event(read_event(), "webReader", READ_INPUT) is None
    assert parse_event(search_event(), "webSearchPrime", SEARCH_INPUT) is None


def test_request_input_mismatch_rejected():
    extra_key = search_event()
    extra_key["part"]["state"]["input"]["extra"] = "x"
    assert parse_event(extra_key, WEB_SEARCH_TOOL, SEARCH_INPUT) is None

    wrong_tool_with_matching_input = read_event()
    wrong_tool_with_matching_input["part"]["state"]["input"] = {"url": READ_URL, "n": 1}
    assert parse_event(wrong_tool_with_matching_input, WEB_READER_TOOL, READ_INPUT) is None

    assert parse_event(search_event(), WEB_SEARCH_TOOL, {"search_query": "甲年报", "x": 1}) is None
    assert parse_event(search_event(), WEB_SEARCH_TOOL, None) is None
    assert parse_event(read_event(), WEB_READER_TOOL, {}) is None


def test_legitimate_empty_search_returns_empty_hits():
    event = search_event([])
    assert parse_event(event, WEB_SEARCH_TOOL, SEARCH_INPUT) == {"kind": "search", "hits": []}


def test_corrupted_output_with_success_claiming_model_text_yields_no_evidence():
    model_noise = {
        "text": "工具已完成，已读取 https://news.example/a 并确认 2025 年报。",
        "role": "assistant",
        "metadata": {"model": "synthetic"},
    }
    for output in (
        "not json",
        encode_output(READ_PAYLOAD, levels=1),
        encode_output(READ_PAYLOAD, levels=3),
        json.dumps(json.dumps({"url": READ_URL})),
        "",
        123,
        b"{}",
    ):
        event = read_event(output=output)
        event.update(copy.deepcopy(model_noise))
        event["part"].update(copy.deepcopy(model_noise))
        event["part"]["state"]["error"] = "ignored"
        assert parse_event(event, WEB_READER_TOOL, READ_INPUT) is None

    missing_output = read_event()
    del missing_output["part"]["state"]["output"]
    missing_output["part"]["text"] = model_noise["text"]
    assert parse_event(missing_output, WEB_READER_TOOL, READ_INPUT) is None

    for bad_payload in ({"error": "rate limited"}, "[1]", [{"title": "x"}]):
        event = search_event(bad_payload)
        event["part"]["text"] = model_noise["text"]
        assert parse_event(event, WEB_SEARCH_TOOL, SEARCH_INPUT) is None

    null_payload = search_event(output=encode_output(None))
    null_payload["part"]["text"] = model_noise["text"]
    assert parse_event(null_payload, WEB_SEARCH_TOOL, SEARCH_INPUT) is None

    single_encoded_empty = search_event(output=encode_output([], levels=1))
    single_encoded_empty["part"]["text"] = model_noise["text"]
    assert parse_event(single_encoded_empty, WEB_SEARCH_TOOL, SEARCH_INPUT) is None

    assert parse_event(read_event(output="not json"), WEB_READER_TOOL, READ_INPUT) is None


def test_missing_output_and_other_top_level_errors_rejected():
    no_output = read_event()
    del no_output["part"]["state"]["output"]
    assert parse_event(no_output, WEB_READER_TOOL, READ_INPUT) is None

    assert parse_event(None, WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event([], WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event({"type": "text"}, WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event({"type": "tool_use"}, WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event({"type": "tool_use", "part": None}, WEB_READER_TOOL, READ_INPUT) is None
    no_state = read_event()
    del no_state["part"]["state"]
    assert parse_event(no_state, WEB_READER_TOOL, READ_INPUT) is None
    no_tool = read_event()
    del no_tool["part"]["tool"]
    assert parse_event(no_tool, WEB_READER_TOOL, READ_INPUT) is None
    assert parse_event(read_event(), None, READ_INPUT) is None


def test_read_rejects_missing_or_empty_content_and_bad_fields():
    for payload in (
        {k: v for k, v in READ_PAYLOAD.items() if k != "content"},
        {**READ_PAYLOAD, "content": ""},
        {**READ_PAYLOAD, "content": "   \n\t"},
        {**READ_PAYLOAD, "content": 2024},
        {**READ_PAYLOAD, "content": None},
        {k: v for k, v in READ_PAYLOAD.items() if k != "title"},
        {**READ_PAYLOAD, "title": None},
        [READ_PAYLOAD],
    ):
        assert parse_event(read_event(payload), WEB_READER_TOOL, READ_INPUT) is None


def test_search_hits_require_all_fields_and_string_values():
    base = {"title": "t", "link": PDF_URL, "content": "c", "refer": "r"}
    for payload in (
        [base, {"title": "missing link"}],
        [{k: v for k, v in base.items() if k != "refer"}],
        [{**base, "link": None}],
        [{**base, "content": 2025}],
        [base, "not a dict"],
        {"hits": [base]},
        {"error": "failed"},
    ):
        assert parse_event(search_event(payload), WEB_SEARCH_TOOL, SEARCH_INPUT) is None


def test_search_preserves_order_and_keeps_only_contract_fields():
    first = {
        "refer": "r1",
        "extra": "ignored",
        "content": "summary one",
        "title": "one",
        "link": "https://issuer.example/report.pdf",
    }
    second = {
        "title": "two",
        "link": READ_URL,
        "content": "summary two",
        "refer": "r2",
    }
    result = parse_event(search_event([first, second]), WEB_SEARCH_TOOL, SEARCH_INPUT)
    assert result == {
        "kind": "search",
        "hits": [
            {
                "title": "one",
                "link": "https://issuer.example/report.pdf",
                "content": "summary one",
                "refer": "r1",
            },
            {
                "title": "two",
                "link": READ_URL,
                "content": "summary two",
                "refer": "r2",
            },
        ],
    }
    assert list(result["hits"][0]) == ["title", "link", "content", "refer"]
    assert parse_event(search_event([]), WEB_SEARCH_TOOL, SEARCH_INPUT) == {
        "kind": "search",
        "hits": [],
    }


def test_exact_input_comparison_rejects_type_confusion():
    payload = [{"title": "t", "link": "l", "content": "c", "refer": "r"}]
    event = search_event(payload)
    assert parse_event(event, WEB_SEARCH_TOOL, {"search_query": "甲年报"}) is not None
    assert parse_event(event, WEB_SEARCH_TOOL, {"search_query": True}) is None
    assert parse_event(event, WEB_SEARCH_TOOL, {"search_query": 1}) is None
    assert parse_event(read_event(), WEB_READER_TOOL, {"url": READ_URL}) is not None
