import hashlib
from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock

import pytest
from test_model_call import completion
from test_run_command import MODEL, PROMPT, SYSTEM, bundle

from ai_compose_kit.application_model_selection import run_for_application
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.model import AttemptLog, ModelError, ModelRequest, ModelResponse, ModelSettings
from ai_compose_kit.run import RunRequest, run

HIGH = "test/c#high"
LOW = "test/c#low"
SETTINGS = ModelSettings("https://example.invalid", (), "test", 20, 10)
USAGE = {
    "input_tokens": 5,
    "output_tokens": 8,
    "reasoning_tokens": None,
    "cached_tokens": None,
    "source": "provider",
}
REQUEST = RunRequest("ack-sample", 2, None, None, None, PROMPT)


@pytest.fixture
def task():
    source = Mock(spec=["get_bundle"])
    source.get_bundle.return_value = bundle(model=None)
    model = Mock(spec=["complete"])
    fixed = completion()
    response = ModelResponse(
        text=fixed["choices"][0]["message"]["content"],
        finish_reason="stop",
        model=fixed["model"],
        usage=USAGE.copy(),
        reasoning_chars=0,
        elapsed_ms=7,
        attempt_log=(AttemptLog(1, "ok", 200, None, 7),),
        attempts=1,
        model_sent="",
    )
    model.complete.side_effect = [
        replace(response, model_sent="a/b"),
        replace(response, model_sent="c", model="reported-v2"),
        replace(response, model_sent="c", model=None, usage=None),
        replace(response, model_sent="a/b"),
    ]
    return source, model


def invoke(task, app, allowed, choice, prompt=PROMPT):
    source, model = task
    return run_for_application(
        source,
        replace(REQUEST, model=choice, prompt=prompt),
        SETTINGS,
        model,
        application_id=app,
        allowed=frozenset(allowed),
    )


def reject(task, app, allowed, choice, prompt=PROMPT, code="UNAUTHORIZED"):
    source, model = task
    before = source.get_bundle.return_value
    calls = list(model.mock_calls)
    with pytest.raises(DefinitionError, match=f"^{code}$"):
        invoke(task, app, allowed, choice, prompt)
    assert model.mock_calls == calls
    assert source.get_bundle.return_value == before


def test_two_applications(task):
    source, model = task
    stored = source.get_bundle.return_value
    first, status = invoke(task, "A", [MODEL], MODEL)
    assert status == 0
    second, status = invoke(task, "B", [HIGH], HIGH)
    assert status == 0
    assert model.complete.call_args_list == [
        ((ModelRequest(SYSTEM, PROMPT.decode(), "a/b", 20, "low"),), {}),
        ((ModelRequest(SYSTEM, PROMPT.decode(), "c", 20, "high"),), {}),
    ]
    assert first["run_id"] != second["run_id"]
    for record, app, selection, effort, reported in [
        (first, "A", MODEL, "low", "reported"),
        (second, "B", HIGH, "high", "reported-v2"),
    ]:
        assert record["application_id"] == app
        assert record["definition_id"] == "ack-sample"
        assert record["definition_revision"] == 2
        assert record["definition_digest"] == hashlib.sha256(stored).hexdigest()
        assert record["model"] == selection
        assert record["request"]["reasoning_effort"] == effort
        assert record["response_model"] == reported
        assert record["usage"] == USAGE
        assert record["elapsed_ms"] == 7
        assert record["tool_policy"] == "deny-all"
        assert record["output"] == "answer"
        assert SYSTEM not in str(record) and PROMPT.decode().strip() not in str(record)
    reject(task, "B", [HIGH], MODEL)
    text = b"Use test/a/b#low"
    third, _ = invoke(task, "B", [HIGH], HIGH, text)
    assert model.complete.call_args.args == (ModelRequest(SYSTEM, text.decode(), "c", 20, "high"),)
    assert third["response_model"] is None and third["usage"] is None
    assert invoke(task, "A", [MODEL], MODEL)[0]["model"] == MODEL
    assert model.complete.call_count == 4
    assert source.get_bundle.return_value == stored


def test_same_app_current_grants(task):
    source, model = task
    stored = source.get_bundle.return_value
    first, _ = invoke(task, "A", [MODEL, HIGH], MODEL)
    snapshot = deepcopy(first)
    second, _ = invoke(task, "A", [HIGH], HIGH)
    assert first["model"] == MODEL and second["model"] == HIGH
    assert first["response_model"] == "reported" and second["response_model"] == "reported-v2"
    assert first["definition_digest"] == second["definition_digest"] == hashlib.sha256(stored).hexdigest()
    assert model.complete.call_args_list == [
        ((ModelRequest(SYSTEM, PROMPT.decode(), "a/b", 20, "low"),), {}),
        ((ModelRequest(SYSTEM, PROMPT.decode(), "c", 20, "high"),), {}),
    ]
    reject(task, "A", [HIGH], MODEL)
    reject(task, "A", [], HIGH)
    reject(task, "A", [LOW], HIGH)
    assert first == snapshot and source.get_bundle.return_value == stored


def test_explicit_choice_beats_suggestion(task):
    source, model = task
    source.get_bundle.return_value = bundle()
    text = b"Use test/a/b#low"
    record, _ = invoke(task, "B", [MODEL, LOW, HIGH], HIGH, text)
    assert record["model"] == HIGH
    assert model.complete.call_args.args == (ModelRequest(SYSTEM, text.decode(), "c", 20, "high"),)
    reject(task, "B", [HIGH], None)
    reject(task, "B", [MODEL, LOW], HIGH, text)
    reject(task, "B", [MODEL, "test/c#medium"], "test/c#medium", code="UNSUPPORTED_POLICY")
    reject(task, "B", [], None)


@pytest.mark.parametrize("suggestion", [MODEL, {"providerID": "test", "model": "a/b", "variant": "low"}])
def test_allowed_suggestion(task, suggestion):
    source, model = task
    source.get_bundle.return_value = bundle(model=suggestion, mode="all")
    record, code = invoke(task, "A", [MODEL], None)
    assert code == 0 and record["model"] == MODEL
    model.complete.assert_called_once_with(ModelRequest(SYSTEM, PROMPT.decode(), "a/b", 20, "low"))


def test_no_choice_or_supported_suggestion(task):
    source, model = task
    reject(task, "A", [MODEL], None)
    source.get_bundle.return_value = bundle(model="test/c#medium")
    reject(task, "A", ["test/c#medium"], None, code="UNSUPPORTED_POLICY")
    reject(task, "A", ["other/c#high"], "other/c#high")
    reject(task, "A", [MODEL], "", code="USAGE")
    reject(task, "A", [MODEL], MODEL, b"\xff", "INVALID_INPUT")
    model.complete.assert_not_called()


@pytest.mark.parametrize("config", [{"disabled": True}, {"mode": "subagent"}])
def test_execution_policy(task, config):
    source, model = task
    source.get_bundle.return_value = bundle(**config)
    reject(task, "A", [MODEL], MODEL)
    model.complete.assert_not_called()


@pytest.mark.parametrize(
    "config,choice", [({"model": None}, MODEL), ({}, "test/a/b#high"), ({"disabled": True}, MODEL)]
)
def test_k3_still_requires_exact_enabled_definition(task, config, choice):
    source, model = task
    source.get_bundle.return_value = bundle(**config)
    with pytest.raises(DefinitionError, match="^UNAUTHORIZED$"):
        run(source, replace(REQUEST, model=choice), SETTINGS, model)
    model.complete.assert_not_called()


def test_k3_success_uses_original_record(task):
    source, model = task
    source.get_bundle.return_value = bundle()
    record, status = run(source, REQUEST, SETTINGS, model)
    assert status == 0 and record["model"] == MODEL
    assert "application_id" not in record
    model.complete.assert_called_once_with(ModelRequest(SYSTEM, PROMPT.decode(), "a/b", 20, "low"))


def test_wrong_revision_stops_before_completion(task):
    source, model = task
    source.get_bundle.return_value = bundle()
    with pytest.raises(DefinitionError, match="^UNAUTHORIZED$"):
        run_for_application(
            source,
            replace(REQUEST, revision=1),
            SETTINGS,
            model,
            application_id="A",
            allowed=frozenset({MODEL}),
        )
    model.complete.assert_not_called()


@pytest.mark.parametrize(
    "error, status, code", [("runtime-timeout", "timed_out", 6), ("runtime-rejected", "failed", 4)]
)
def test_failure_record(task, error, status, code):
    _, model = task
    model.complete.side_effect = ModelError(error, "synthetic detail", elapsed_ms=8)
    record, exit_code = invoke(task, "B", [HIGH], HIGH)
    assert exit_code == code and record["status"] == status
    assert record["application_id"] == "B" and record["model"] == HIGH
    assert record["elapsed_ms"] == 8 and record["response_model"] is None
    assert "synthetic detail" not in str(record)
    model.complete.assert_called_once_with(ModelRequest(SYSTEM, PROMPT.decode(), "c", 20, "high"))
