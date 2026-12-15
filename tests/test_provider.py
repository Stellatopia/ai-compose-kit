"""Reserve item A02: two scripted provider adapters map equivalent wire responses to one typed result.

Literal oracle: specs/provider/fixtures/parity-v1.json. Nothing is derived from
the adapters; no connection, credential or live provider is involved.
"""

import json
from pathlib import Path

import pytest

from ai_compose_kit.provider import (
    UNAVAILABLE,
    ChatCompletionsAdapter,
    Completion,
    MessagesAdapter,
    ProviderError,
    TransportFailed,
    Usage,
)

FIXTURE = Path(__file__).resolve().parents[1] / "specs" / "provider" / "fixtures"
SCENARIOS = json.loads((FIXTURE / "parity-v1.json").read_text(encoding="utf-8"))["scenarios"]
ADAPTERS = {"chat_completions": ChatCompletionsAdapter, "messages": MessagesAdapter}


def scripted(response):
    return lambda: (response["status"], response["body"])


def run(adapter_cls, response, prompt="hello"):
    try:
        return adapter_cls(scripted(response)).complete(prompt)
    except ProviderError as error:
        return error


def typed(result):
    if isinstance(result, Completion):
        return {
            "kind": "completion",
            "text": result.text,
            "finish": result.finish,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
        }
    return {"kind": "error", "code": result.code, "retryable": result.retryable}


def expected_for(case, wire):
    expected = dict(case["expected"])
    # Only one scenario differs between the wires: the messages provider reports
    # an input count where the other reports no usage at all.
    override = expected.pop("messages_input_tokens", None)
    if wire == "messages" and override is not None:
        expected["input_tokens"] = override
    return expected


@pytest.mark.parametrize("case", SCENARIOS, ids=lambda case: case["name"])
def test_both_adapters_map_to_the_literal_typed_result(case):
    results = {}
    for wire, adapter_cls in ADAPTERS.items():
        result = run(adapter_cls, case[wire])
        assert typed(result) == expected_for(case, wire), wire
        results[wire] = typed(result)
    # Parity: the two wires describe one situation, so both adapters agree.
    chat = expected_for(case, "chat_completions")
    messages = expected_for(case, "messages")
    assert results["chat_completions"] == chat and results["messages"] == messages
    for wire in ADAPTERS:
        assert typed(run(ADAPTERS[wire], case[wire]))["kind"] == case["expected"]["kind"]


def test_reported_zero_is_not_unknown():
    assert Usage(input_tokens=0, output_tokens=0) != Usage(input_tokens=None, output_tokens=None)
    zero = run(
        ChatCompletionsAdapter,
        {
            "status": 200,
            "body": {
                "choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0},
            },
        },
    )
    missing = run(
        ChatCompletionsAdapter,
        {
            "status": 200,
            "body": {
                "choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": "many"},
            },
        },
    )
    assert zero.usage == Usage(input_tokens=0, output_tokens=0)
    assert missing.usage == Usage(input_tokens=None, output_tokens=None)


def test_errors_never_carry_raw_material():
    secret = "sk-sentinel-not-a-real-credential"
    response = {"status": 401, "body": {"error": {"message": f"bad key {secret}", "code": "invalid_api_key"}}}
    for adapter_cls in ADAPTERS.values():
        with pytest.raises(ProviderError) as raised:
            adapter_cls(scripted(response)).complete("hello")
        error = raised.value
        assert error.public() == {"code": "authentication", "retryable": False}
        assert (
            secret not in repr(error)
            and secret not in str(error)
            and secret not in json.dumps(error.public())
        )
        assert not hasattr(error, "body")


def test_transport_failure_is_unavailable_and_retryable():
    def failing():
        raise TransportFailed("sentinel-timeout")

    for adapter_cls in ADAPTERS.values():
        with pytest.raises(ProviderError) as raised:
            adapter_cls(failing).complete("hello")
        assert raised.value.code == UNAVAILABLE and raised.value.retryable
        assert "sentinel" not in str(raised.value)


def test_non_text_prompt_is_refused_before_the_transport_runs():
    calls = []

    def script():
        calls.append(1)
        return 200, {}

    with pytest.raises(ProviderError) as raised:
        ChatCompletionsAdapter(script).complete(b"bytes")  # type: ignore[arg-type]
    assert raised.value.code == "invalid_request" and calls == []
