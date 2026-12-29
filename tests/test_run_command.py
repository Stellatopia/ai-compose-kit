import hashlib
import io
import json
import sys
import traceback
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from test_model_call import KEY, REQUEST, completion, reply, slow

from ai_compose_kit import __main__ as cli
from ai_compose_kit import model
from ai_compose_kit.definition import import_native
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.model import MODEL_INPUT_LIMIT_CHARS, HttpModel, ModelError, ModelSettings
from ai_compose_kit.run import MAX_PROMPT_BYTES, RunRequest, run

pytest_plugins = ("test_model_call",)

SYSTEM = "synthetic system instruction"
PROMPT = "合成问题\n".encode()
ARGS = ["run", "--id", "ack-sample", "--revision", "2"]
MODEL = "test/a/b#low"


def bundle(**overrides):
    config = {
        "description": "Sample",
        "system": SYSTEM,
        "mode": "primary",
        "model": MODEL,
        "permissions": [{"action": "read", "resource": "*", "effect": "allow"}],
        **overrides,
    }
    if config["model"] is None:
        del config["model"]
    native = json.dumps({"agents": {"ack-sample": config}}).encode()
    return import_native(native, name="Sample", revision=2)


@pytest.fixture
def command(server, monkeypatch, capsysbinary):
    settings = server.settings
    monkeypatch.setenv("AICOMPOSEKIT_LLM_BASE_URL", settings.base_url)
    monkeypatch.setenv("AICOMPOSEKIT_TOKEN_COMMAND", " ".join(settings.token_command))
    monkeypatch.setenv("AICOMPOSEKIT_LLM_PROVIDER_ID", settings.provider_id)
    monkeypatch.setenv("AICOMPOSEKIT_MODEL_OUTPUT_LIMIT", "20")
    monkeypatch.setenv("AICOMPOSEKIT_DATABASE_URL", "in-memory")
    source = SimpleNamespace(data=bundle())

    def get_bundle(definition_id, revision):
        if source.data is None or (definition_id, revision) != ("ack-sample", 2):
            raise DefinitionError("NOT_FOUND")
        return source.data

    source.get_bundle = get_bundle
    monkeypatch.setattr(cli, "RevisionStore", lambda _: source)

    def invoke(*options, prompt=PROMPT):
        stream = io.BytesIO(prompt)
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=stream))
        code = cli.main([*ARGS, *options])
        out, err = capsysbinary.readouterr()
        for secret in (SYSTEM.encode(), PROMPT.strip(), KEY.encode()):
            assert secret not in out + err
        return code, out, err, stream.tell()

    return source, invoke


def test_success(command, server):
    source, invoke = command
    data = completion(reasoning_content="why")
    data["usage"] = {"prompt_tokens": 5, "completion_tokens": 8}
    server.responses.append(reply(data))
    code, out, err, _ = invoke("--model", MODEL)
    assert code == 0 and not err
    result = json.loads(out)
    assert out == json.dumps(result, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    assert uuid.UUID(result["run_id"]).version == 4
    datetime.strptime(result["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    attempt = result["attempt_log"][0]
    assert 0 <= attempt["elapsed_ms"] <= result["elapsed_ms"]
    assert result == {
        "schema_version": 1,
        "run_id": result["run_id"],
        "request_id": result["run_id"],
        "status": "succeeded",
        "error": None,
        "definition_id": "ack-sample",
        "definition_revision": 2,
        "definition_digest": hashlib.sha256(source.data).hexdigest(),
        "harness": {"id": "ai-compose-kit", "version": "0.1.0.dev0"},
        "model": MODEL,
        "tool_policy": "deny-all",
        "request": {
            "model": "a/b",
            "reasoning_effort": "low",
            "max_tokens": 20,
            "temperature": 0.1,
            "prompt_sha256": hashlib.sha256(PROMPT).hexdigest(),
            "prompt_chars": len(PROMPT.decode()),
        },
        "output": "answer",
        "finish_reason": "stop",
        "response_model": "reported",
        "usage": {
            "input_tokens": 5,
            "output_tokens": 8,
            "reasoning_tokens": None,
            "cached_tokens": None,
            "source": "provider",
        },
        "reasoning_chars": 3,
        "elapsed_ms": result["elapsed_ms"],
        "attempt_log": [
            {
                "n": 1,
                "result": "ok",
                "status": 200,
                "provider_code": None,
                "elapsed_ms": attempt["elapsed_ms"],
            }
        ],
        "attempts": 1,
        "created_at": result["created_at"],
    }
    [(method, path, _, body)] = server.requests
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert body == {
        "model": "a/b",
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": PROMPT.decode()}],
        "max_tokens": 20,
        "temperature": 0.1,
        "reasoning_effort": "low",
    }


@pytest.mark.parametrize("variant", ["", "high", "max"])
def test_object_model(command, server, variant):
    source, invoke = command
    model = {"providerID": "test", "model": "a/b"}
    if variant:
        model["variant"] = variant
    source.data = bundle(model=model, mode="all")
    server.responses.append(reply(completion()))
    name = "test/a/b" + ("#" + variant if variant else "")
    code, out, err, _ = invoke("--model", name, "--request-id", "界" * 42 + "ab")
    assert code == 0 and not err
    result = json.loads(out)
    assert result["request_id"] == "界" * 42 + "ab"
    assert result["model"] == name
    assert result["request"]["reasoning_effort"] == variant
    body = server.requests[0][-1]
    assert body["model"] == "a/b"
    assert body.get("reasoning_effort", "") == variant
    assert ("reasoning_effort" in body) == bool(variant)


def reject(server, outcome, error, code):
    assert outcome[:3] == (code, b"", json.dumps({"error": error}, separators=(",", ":")).encode() + b"\n")
    assert server.requests == []


@pytest.mark.parametrize(
    "option,value",
    [
        ("--timeout-s", "0"),
        ("--timeout-s", "3601"),
        ("--timeout-s", "abc"),
        ("--request-id", "界" * 43),
        ("--model", "bad"),
        ("--model", "test/a#"),
    ],
)
def test_usage(command, server, monkeypatch, option, value):
    monkeypatch.setattr(ModelSettings, "from_env", lambda: pytest.fail("read settings"))
    outcome = command[1](option, value)
    reject(server, outcome, "USAGE", 2)
    assert outcome[3] == 0


def test_config_before_stdin_and_store(command, server, monkeypatch):
    monkeypatch.delenv("AICOMPOSEKIT_DATABASE_URL")
    monkeypatch.delenv("AICOMPOSEKIT_LLM_BASE_URL")
    outcome = command[1]()
    reject(server, outcome, "MODEL_UNAVAILABLE", 4)
    assert outcome[3] == 0


@pytest.mark.parametrize("missing", [True, False])
def test_storage_before_decode(command, server, monkeypatch, missing):
    def unavailable(*args):
        raise DefinitionError("STORAGE_ERROR")

    if missing:
        monkeypatch.delenv("AICOMPOSEKIT_DATABASE_URL")
    else:
        command[0].get_bundle = unavailable
    outcome = command[1](prompt=b"\xff")
    reject(server, outcome, "STORAGE_ERROR", 4)
    assert outcome[3] == 1


def test_not_found(command, server):
    command[0].data = None
    reject(server, command[1](prompt=b""), "NOT_FOUND", 3)


@pytest.mark.parametrize(
    "config,options,error",
    [
        ({"disabled": True}, [], "UNAUTHORIZED"),
        ({"mode": "subagent"}, [], "UNAUTHORIZED"),
        ({"model": None}, [], "UNAUTHORIZED"),
        ({"model": "other/a/b#low"}, [], "UNAUTHORIZED"),
        ({}, ["--model", "test/a/b"], "UNAUTHORIZED"),
        ({}, ["--model", "test/a#low"], "UNAUTHORIZED"),
        ({}, ["--model", "other/a/b#low"], "UNAUTHORIZED"),
        ({"model": "test/a#medium"}, ["--model", MODEL], "UNAUTHORIZED"),
        ({"model": "test/a#medium"}, [], "UNSUPPORTED_POLICY"),
    ],
)
def test_policy_before_input(command, server, config, options, error):
    command[0].data = bundle(**config)
    reject(server, command[1](*options, prompt=b"\xff"), error, 2)


@pytest.mark.parametrize(
    "prompt",
    [
        b"",
        b"\xff",
        b"x" * (MODEL_INPUT_LIMIT_CHARS - len(SYSTEM) + 1),
        b"x" * (MAX_PROMPT_BYTES + 10),
    ],
)
def test_invalid_input(command, server, prompt):
    outcome = command[1](prompt=prompt)
    reject(server, outcome, "INVALID_INPUT", 2)
    assert outcome[3] == min(len(prompt), MAX_PROMPT_BYTES + 1)


def test_inclusive_character_limit(command, server):
    prompt = "😀".encode() * (MODEL_INPUT_LIMIT_CHARS - len(SYSTEM))
    server.responses.append(reply(completion()))
    code, out, err, _ = command[1]("--timeout-s", "3600", prompt=prompt)
    assert code == 0 and not err and len(server.requests) == 1
    assert json.loads(out)["request"]["prompt_chars"] == MODEL_INPUT_LIMIT_CHARS - len(SYSTEM)


@pytest.mark.parametrize(
    "response,module_code,error",
    [
        (slow("body"), "runtime-timeout", "TIMEOUT"),
        (None, "runtime-unavailable", "MODEL_UNAVAILABLE"),
        (reply({}, 403), "runtime-rejected", "MODEL_REJECTED"),
        (
            reply(completion(content=KEY, finish="length") | {"usage": {"completion_tokens": 20}}),
            "runtime-failed",
            "MODEL_FAILED",
        ),
        (reply(b"x" * (8 * 1024 * 1024 + 1)), "runtime-output-limit", "OUTPUT_LIMIT"),
        (reply({"error": {"code": 1261}}, 400), "model-input-too-large", "MODEL_REJECTED"),
        (
            reply(completion(finish="model_context_window_exceeded")),
            "model-input-too-large",
            "MODEL_REJECTED",
        ),
    ],
)
def test_failure(command, server, monkeypatch, response, module_code, error):
    if response is None:
        monkeypatch.setenv("AICOMPOSEKIT_TOKEN_COMMAND", "/usr/bin/false")
    else:
        server.responses.append(response)
    code, out, err, _ = command[1]("--timeout-s", "1")
    assert not err and code == (6 if error == "TIMEOUT" else 4)
    result = json.loads(out)
    assert result["error"] == error
    assert result["status"] == ("timed_out" if code == 6 else "failed")
    assert "output" not in result and "detail" not in result
    assert {"usage", "finish_reason", "response_model", "reasoning_chars", "elapsed_ms"} <= result.keys()
    assert result["elapsed_ms"] >= 0 and result["reasoning_chars"] == 0
    assert (
        result["attempts"] == len(result["attempt_log"]) == len(server.requests) == int(response is not None)
    )
    if response is not None:
        assert result["attempt_log"][0]["result"] == module_code
    if module_code == "runtime-failed":
        assert result["finish_reason"] == "length"
        assert result["response_model"] == "reported"
        assert result["usage"]["output_tokens"] == 20


def test_timeout_before_retry(command, server):
    server.responses.append(reply({}, 429))
    code, out, err, _ = command[1]("--timeout-s", "1")
    assert code == 6 and not err and len(server.requests) == 1
    result = json.loads(out)
    assert result["error"] == "TIMEOUT"
    assert result["attempt_log"][0]["result"] == "runtime-unavailable"
    assert result["attempt_log"][0]["status"] == 429


def test_library_error_is_sanitized(command, server):
    source = command[0]
    request = RunRequest("ack-sample", 2, None, None, None, PROMPT + b"\xff")
    with pytest.raises(DefinitionError) as caught:
        run(source, request, server.settings)
    assert caught.value.code == "INVALID_INPUT"
    diagnostic = "".join(traceback.format_exception(caught.value))
    assert all(value not in diagnostic for value in (SYSTEM, PROMPT.decode().strip(), KEY))
    assert not server.requests


@pytest.mark.parametrize("status", [200, 403])
def test_response_credential_echo(command, server, status):
    data = completion(content=f"answer {KEY}", finish="stop" if status == 200 else KEY)
    data["model"] = KEY
    data["error"] = {"code": KEY}
    server.responses.append(reply(data, status))
    code, out, err, _ = command[1]()
    assert code == (0 if status == 200 else 4) and not err
    result = json.loads(out)
    assert result["response_model"] == "[redacted]"
    assert result["attempt_log"][0]["provider_code"] == "[redacted]"
    if status == 200:
        assert result["output"] == "answer [redacted]"
    else:
        assert result["finish_reason"] == "[redacted]"
        assert result["error"] == "MODEL_REJECTED"
    assert len(server.requests) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("content", "\ud800"),
        ("model", "\udfff"),
        ("finish_reason", "\ud800"),
        ("code", "\ud800"),
        ("prompt_tokens", float("nan")),
        ("prompt_tokens", float("inf")),
        ("prompt_tokens", -float("inf")),
        ("prompt_tokens", {"nested": KEY}),
    ],
)
def test_invalid_response_field(command, server, field, value):
    data = completion(reasoning="abc")
    data["usage"] = {"completion_tokens": 7}
    if field == "prompt_tokens":
        data["usage"][field] = value
    elif field == "code":
        data["error"] = {field: value}
    elif field == "model":
        data[field] = value
    elif field == "finish_reason":
        data["choices"][0][field] = value
    else:
        data["choices"][0]["message"][field] = value
    server.responses.append(reply(data))
    code, out, err, _ = command[1]()
    assert code == 4 and not err and out.count(b"\n") == 1
    result = json.loads(out, parse_constant=pytest.fail)
    assert result["error"] == "MODEL_FAILED" and "output" not in result
    assert result["attempts"] == len(server.requests) == 1
    assert result["attempt_log"][0]["result"] == "runtime-failed"
    assert result["attempt_log"][0]["provider_code"] is None
    assert result["response_model"] == (None if field == "model" else "reported")
    assert result["finish_reason"] == (None if field == "finish_reason" else "stop")
    assert result["usage"]["output_tokens"] == 7 and result["usage"]["input_tokens"] is None
    assert result["reasoning_chars"] == 3


@pytest.mark.parametrize("status", [429, 503])
def test_invalid_usage_preserves_retry(command, server, status):
    server.responses.extend([reply({"usage": {"prompt_tokens": "0"}}, status), reply(completion())])
    waits = []
    model = HttpModel(server.settings, sleep=waits.append)
    request = RunRequest("ack-sample", 2, None, None, None, PROMPT)
    result, code = run(command[0], request, server.settings, model)
    assert code == 0 and result["output"] == "answer"
    assert waits == [2]
    assert len(server.requests) == result["attempts"] == 2
    assert [(entry["status"], entry["result"]) for entry in result["attempt_log"]] == [
        (status, "runtime-unavailable"),
        (200, "ok"),
    ]


@pytest.mark.parametrize(
    "status,provider_code,reason",
    [(403, None, "runtime-rejected"), (400, "1261", "model-input-too-large")],
)
def test_invalid_usage_preserves_rejection(command, server, status, provider_code, reason):
    data = {"usage": {"prompt_tokens": "0", "completion_tokens": 7}}
    if provider_code:
        data["error"] = {"code": provider_code}
    server.responses.append(reply(data, status))
    code, out, err, _ = command[1]()
    assert code == 4 and not err
    result = json.loads(out)
    assert result["error"] == "MODEL_REJECTED"
    assert result["attempts"] == len(server.requests) == 1
    assert result["attempt_log"][0]["result"] == reason
    assert result["attempt_log"][0]["provider_code"] == provider_code
    assert result["usage"]["input_tokens"] is None
    assert result["usage"]["output_tokens"] == 7


@pytest.mark.parametrize(
    "secret,encoded,suffix",
    [
        (KEY, r"\u0073ynthetic-test-sentinel", '"}'),
        ('synthetic"marker', r"synthetic\"marker", '"}'),
        (KEY, "synthetic-test-sentine", ""),
    ],
)
def test_diagnostic_echo(server, monkeypatch, secret, encoded, suffix):
    monkeypatch.setattr(model, "read_key", lambda _: secret)
    body = ('{"safe":"visible","message":"' + encoded + suffix).encode()
    server.responses.append(reply(body, 400))
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings).complete(REQUEST)
    error = caught.value
    assert error.code == "runtime-rejected" and len(server.requests) == 1
    assert "visible" in error.detail
    for diagnostic in (error.detail, str(error), "".join(traceback.format_exception(error))):
        assert secret not in diagnostic and encoded not in diagnostic


def test_rotated_response_fields(server, monkeypatch):
    prior = "synthetic-prior-marker"
    keys = iter([prior, KEY])
    monkeypatch.setattr(model, "read_key", lambda _: next(keys))
    data = completion(content=prior + " " + KEY) | {"model": prior, "error": {"code": prior}}
    server.responses.extend([reply({}, 503), reply(data)])
    result = HttpModel(server.settings, sleep=lambda _: None).complete(REQUEST)
    assert result.attempts == len(server.requests) == 2
    assert result.text == "[redacted] [redacted]"
    assert result.model == result.attempt_log[1].provider_code == "[redacted]"


def test_numeric_usage_collision(command, server, monkeypatch):
    monkeypatch.setattr(model, "read_key", lambda _: "93762844")
    usage = {"prompt_tokens": 93762844, "completion_tokens": 93762845}
    server.responses.append(reply(completion() | {"usage": usage}))
    code, out, err, _ = command[1]()
    assert code == 0 and not err and b"93762844" not in out
    result = json.loads(out)
    assert result["usage"]["input_tokens"] is None
    assert result["usage"]["output_tokens"] == 93762845


@pytest.mark.parametrize("content", [SYSTEM + PROMPT.decode(), PROMPT.decode().strip()])
def test_full_input_echo(command, server, content):
    server.responses.append(reply(completion(content=content + " safe")))
    code, out, err, _ = command[1]()
    assert code == 0 and not err
    assert json.loads(out)["output"] == "[redacted]" * (1 + content.startswith(SYSTEM)) + " safe"


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_reasoning_surrogate(command, server, field):
    server.responses.append(reply(completion(**{field: "\ud800"})))
    code, out, err, _ = command[1]()
    assert code == 4 and not err and len(server.requests) == 1
    result = json.loads(out)
    assert result["error"] == "MODEL_FAILED" and "output" not in result
    assert result["attempt_log"][0]["result"] == "runtime-failed"


@pytest.mark.parametrize("provider_code", [1261, "1261"])
def test_rotated_rejection(command, server, monkeypatch, provider_code):
    keys = iter(["1261", KEY])
    monkeypatch.setattr(model, "read_key", lambda _: next(keys))
    server.responses.extend([reply({}, 503), reply({"error": {"code": provider_code}}, 400)])
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings, sleep=lambda _: None).complete(REQUEST)
    error = caught.value
    assert error.code == "model-input-too-large" and error.attempts == len(server.requests) == 2
    assert error.attempt_log[1].provider_code == "[redacted]"
    assert "1261" not in error.detail


def test_trimmed_input_echo_preserves_fragments(command, server):
    command[0].data = bundle(system="  synthetic system instruction  ")
    server.responses.append(reply(completion(content="system instruction / " + SYSTEM)))
    code, out, err, _ = command[1]()
    assert code == 0 and not err and len(server.requests) == 1
    assert json.loads(out)["output"] == "system instruction / [redacted]"


@pytest.mark.parametrize("prompt", ["a", "red", "d", "redacted", "x"])
def test_echo_marker_overlap(command, server, prompt):
    server.responses.append(reply(completion(content=f"{KEY} {prompt} {KEY}")))
    code, out, err, _ = command[1](prompt=prompt.encode())
    assert code == 0 and not err and len(server.requests) == 1
    assert json.loads(out)["output"] == "[redacted] [redacted] [redacted]"


@pytest.mark.parametrize("raw", [b"safe data", b"safe text", b"safe response", b"Z" * 299 + b"a"])
def test_complete_diagnostic_suffix(server, raw):
    server.responses.append(reply(raw, 403))
    request = model.ModelRequest("text block", "alpha", "a/b", 30)
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings).complete(request)
    assert caught.value.code == "runtime-rejected" and len(server.requests) == 1
    assert caught.value.detail.endswith(raw.decode())


@pytest.mark.parametrize("length", [299, 300, 301, 307])
def test_interrupted_diagnostic_suffix(server, monkeypatch, length):
    key = "synth-" + "K" * (length - 165)
    monkeypatch.setattr(model, "read_key", lambda _: key)
    safe = "x" * 160
    raw = (safe + key[:-1]).encode()
    assert len(raw) == length
    server.responses.append(reply(raw, 403).replace(b"Content-Length: ", b"Content-Length: 1"))
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings).complete(REQUEST)
    error = caught.value
    assert error.code == "runtime-rejected" and len(server.requests) == 1
    assert error.detail.endswith(safe)
    assert "synth-" not in str(error) and "synth-" not in "".join(traceback.format_exception(error))


def test_escaped_diagnostic_marker_overlap(server):
    raw = rb'{"safe":"\u8d44\u6599","message":"\u0073ynthetic-test-sentinel"}'
    server.responses.append(reply(raw, 403))
    request = model.ModelRequest("text block", "red", "a/b", 30)
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings).complete(request)
    assert caught.value.detail.endswith(r'{"safe":"\u8d44\u6599","message":"[redacted]"}')
