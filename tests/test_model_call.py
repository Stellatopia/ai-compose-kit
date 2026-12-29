import http.client
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import replace
from types import SimpleNamespace

import pytest

from ai_compose_kit import model
from ai_compose_kit.credential import read_key
from ai_compose_kit.model import (
    MODEL_INPUT_LIMIT_CHARS,
    HttpModel,
    ModelError,
    ModelRequest,
    ModelSettings,
)

REQUEST = ModelRequest("系统", "问题", "a/b", 30)
KEY = "synthetic-test-sentinel"


def reply(data, status=200, headers=b""):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return (
        f"HTTP/1.1 {status} Test\r\nContent-Length: {len(body)}\r\n".encode()
        + headers
        + b"Connection: close\r\n\r\n"
        + body
    )


def completion(content="answer", finish="stop", **fields):
    return {
        "model": "reported",
        "choices": [{"finish_reason": finish, "message": {"content": content, **fields}}],
    }


@pytest.fixture
def server():
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            method, path, _ = self.rfile.readline().decode().split()
            headers = {}
            while (line := self.rfile.readline()) != b"\r\n":
                name, value = line.decode().split(":", 1)
                headers[name.lower()] = value.strip()
            body = self.rfile.read(int(headers["content-length"]))
            self.server.requests.append((method, path, headers, json.loads(body)))
            response = self.server.responses.pop(0)
            try:
                if callable(response):
                    response(self.wfile)
                else:
                    self.wfile.write(response)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as service:
        service.requests = []
        service.responses = []
        service.settings = ModelSettings(
            f"http://127.0.0.1:{service.server_address[1]}/v1", ("/bin/echo", KEY), "test", 20, 10
        )
        thread = threading.Thread(target=service.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield service
        finally:
            service.shutdown()
            thread.join()


@pytest.mark.parametrize("variant", ["", "low", "high", "max"])
@pytest.mark.parametrize("suffix", ["", "/"])
def test_request(server, variant, suffix, monkeypatch):
    for name in ("http_proxy", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:0")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server.responses.append(reply(completion()))
    settings = replace(server.settings, base_url=server.settings.base_url + suffix)
    result = HttpModel(settings).complete(replace(REQUEST, variant=variant))
    [(method, path, headers, body)] = server.requests
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert headers["authorization"] == f"Bearer {KEY}"
    assert headers["content-type"] == "application/json"
    assert "user-agent" not in headers
    expected = {
        "model": "a/b",
        "temperature": 0.1,
        "max_tokens": 20,
        "messages": [{"role": "system", "content": "系统"}, {"role": "user", "content": "问题"}],
    }
    if variant:
        expected["reasoning_effort"] = variant
    assert body == expected
    assert (result.text, result.model_sent, result.model, result.finish_reason) == (
        "answer",
        "a/b",
        "reported",
        "stop",
    )
    assert result.attempt_log[0].result == "ok"
    assert result.usage is None


def failure(server, code, request=REQUEST, **kwargs):
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings, **kwargs).complete(request)
    error = caught.value
    assert error.code == code
    assert error.detail and KEY not in str(error)
    assert error.elapsed_ms >= 0
    assert len(error.attempt_log) == error.attempts
    assert KEY not in "".join(traceback.format_exception(error))
    return error


@pytest.mark.parametrize(
    "fields,expected,count",
    [
        ({"reasoning_content": "推理"}, "answer", 2),
        ({"reasoning": "abc"}, "answer", 3),
        ({"content": "  <think>x</think>  yes "}, "yes ", 16),
        ({"content": "<think>x</think><think>y</think>ok"}, "<think>y</think>ok", 16),
        ({"content": "ok<think>x</think>"}, "ok<think>x</think>", 0),
        ({"reasoning_content": "", "reasoning": "abc"}, "answer", 3),
        ({"reasoning_content": "  ", "reasoning": "abc"}, "answer", 3),
        ({"reasoning_content": "x", "reasoning": "abc", "content": "<think>y</think>ok"}, "ok", 1),
    ],
)
def test_reasoning(server, fields, expected, count):
    server.responses.append(reply(completion(**fields)))
    result = HttpModel(server.settings).complete(REQUEST)
    assert (result.text, result.reasoning_chars) == (expected, count)


@pytest.mark.parametrize("content,count", [("  ", 0), ("<think>x", 8), ("<think>x</think>  ", 16)])
def test_missing_text(server, content, count):
    server.responses.append(reply(completion(content)))
    assert failure(server, "runtime-failed").reasoning_chars == count


@pytest.mark.parametrize(
    "usage,expected",
    [
        (None, None),
        ({}, [None, None, None, None]),
        (
            {
                "prompt_tokens": 3,
                "completion_tokens": 4,
                "completion_tokens_details": {"reasoning_tokens": 2},
                "prompt_tokens_details": {"cached_tokens": 0},
            },
            [3, 4, 2, 0],
        ),
    ],
)
def test_usage(server, usage, expected):
    server.responses.append(reply(dict(completion(), usage=usage)))
    actual = HttpModel(server.settings).complete(REQUEST).usage
    if expected is None:
        assert actual is None
    else:
        assert actual == dict(
            zip(
                ["input_tokens", "output_tokens", "reasoning_tokens", "cached_tokens", "source"],
                [*expected, "provider"],
                strict=True,
            )
        )


@pytest.mark.parametrize(
    "finish,code",
    [
        ("length", "runtime-failed"),
        ("sensitive", "runtime-failed"),
        ("model_context_window_exceeded", "model-input-too-large"),
    ],
)
def test_finish(server, finish, code):
    data = dict(completion(finish=finish, reasoning="abc"), usage={"completion_tokens": 12})
    server.responses.append(reply(data))
    error = failure(server, code)
    assert (error.model, error.finish_reason, error.reasoning_chars) == ("reported", finish, 3)
    assert error.usage["output_tokens"] == 12
    assert len(server.requests) == 1


@pytest.mark.parametrize(
    "raw,code",
    [
        (b"BAD STATUS\r\n", "runtime-failed"),
        (reply(b"\xff"), "runtime-failed"),
        (reply(b"bad json"), "runtime-failed"),
        (reply({"choices": []}), "runtime-failed"),
        (reply(b"a" * (8 * 1024 * 1024 + 1)), "runtime-output-limit"),
        (reply({}, 302, b"Location: /other\r\n"), "runtime-rejected"),
        (reply({}, 302, b"Location: /other\r\n")[:-1], "runtime-rejected"),
        (reply({"error": {"code": 1261}}, 400), "model-input-too-large"),
    ],
)
def test_invalid_response(server, raw, code):
    server.responses.append(raw)
    error = failure(server, code)
    assert error.attempts == len(server.requests) == 1
    assert error.model is error.usage is error.finish_reason is None
    assert error.reasoning_chars == 0


def test_provider_error(server):
    data = {"message": "a" * 310, "error": {"code": "ABC"}}
    server.responses.append(reply(data, 403))
    error = failure(server, "runtime-rejected")
    assert error.attempt_log[0].provider_code == "ABC"
    assert "403" in error.detail and "ABC" in error.detail
    assert error.detail.endswith(json.dumps(data)[:300])
    server.responses.append(reply({"message": KEY}, 400))
    failure(server, "runtime-rejected")
    assert len(server.requests) == 2


@pytest.mark.parametrize(
    "request_args",
    [
        {"variant": "medium"},
        {"max_output_tokens": False},
        {"max_output_tokens": 0},
        {"max_output_tokens": -1},
        {"max_output_tokens": 2.5},
    ],
)
def test_invalid_request(server, request_args):
    with pytest.raises(ValueError):
        HttpModel(server.settings).complete(replace(REQUEST, **request_args))
    assert not server.requests


def test_input_limit(server):
    request = replace(REQUEST, prompt="字" * (MODEL_INPUT_LIMIT_CHARS - 2), max_output_tokens=1)
    assert (
        failure(server, "model-input-too-large", replace(request, prompt=request.prompt + "字")).attempts == 0
    )
    assert not server.requests
    server.responses.append(reply(completion()))
    HttpModel(server.settings).complete(request)
    assert server.requests[0][3]["max_tokens"] == 1


@pytest.mark.parametrize(
    "first,status", [(b"", None), (reply(completion())[:-1], 200), (reply({}, 429), 429)]
)
def test_retry(server, first, status):
    server.responses.extend([first, reply(completion())])
    waits = []
    result = HttpModel(server.settings, sleep=waits.append).complete(REQUEST)
    assert waits == [2]
    assert result.attempts == 2
    assert [(a.status, a.result) for a in result.attempt_log] == [
        (status, "runtime-unavailable"),
        (200, "ok"),
    ]


def test_retry_and_reread(server, tmp_path):
    counter = tmp_path / "calls"
    script = (
        "import pathlib,sys\np=pathlib.Path(sys.argv[1])\np.open('a').write('x')\nprint(len(p.read_text()))"
    )
    server.settings = replace(server.settings, token_command=(sys.executable, "-c", script, str(counter)))
    server.responses.extend([reply({}, 500), reply({}, 503), reply(completion())])
    waits = []
    result = HttpModel(server.settings, sleep=waits.append).complete(REQUEST)
    assert waits == [2, 4]
    assert result.attempts == 3
    assert [a.n for a in result.attempt_log] == [1, 2, 3]
    assert [a.status for a in result.attempt_log] == [500, 503, 200]
    assert [a.result for a in result.attempt_log] == ["runtime-unavailable", "runtime-unavailable", "ok"]
    assert [r[2]["authorization"] for r in server.requests] == ["Bearer 1", "Bearer 2", "Bearer 3"]
    assert counter.read_text() == "xxx"


def test_exhaustion(server):
    server.responses.extend([reply({}, 500)] * 3)
    waits = []
    assert failure(server, "runtime-unavailable", sleep=waits.append).attempts == 3
    assert waits == [2, 4]


def slow(part):
    def send(stream):
        prefix = {
            "status": b"",
            "header": b"HTTP/1.1 200 OK\r\nX-Slow: ",
            "body": b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n",
        }[part]
        stream.write(prefix)
        for byte in b"HTTP/1.1 200 OK\r\n":
            stream.write(bytes([byte]))
            time.sleep(0.25)

    return send


@pytest.mark.parametrize("part", ["body", "status", "header"])
def test_slow_response(server, part):
    server.settings = replace(server.settings, timeout_s=1)
    server.responses.append(slow(part))
    error = failure(server, "runtime-timeout")
    assert error.attempts == 1
    assert 900 <= error.elapsed_ms < 2000


@pytest.mark.parametrize("first_delay", [1, 2.5])
def test_no_time_to_retry(server, first_delay):
    server.settings = replace(server.settings, timeout_s=3)

    def delayed(stream):
        time.sleep(first_delay)
        stream.write(reply({}, 500))

    server.responses.append(delayed)
    waits = []
    error = failure(server, "runtime-timeout", sleep=waits.append)
    assert waits == []
    assert error.attempts == 1 and error.attempt_log[0].status == 500


@pytest.mark.parametrize("first_delay", [0, 0.8])
def test_shared_deadline(server, first_delay):
    server.settings = replace(server.settings, timeout_s=3)

    def delayed(stream):
        time.sleep(first_delay)
        stream.write(reply({}, 500))

    server.responses.extend([delayed, slow("body")])
    error = failure(server, "runtime-timeout", sleep=lambda _: None)
    assert error.attempts == 2
    assert [a.result for a in error.attempt_log] == ["runtime-unavailable", "runtime-timeout"]
    assert 2900 <= error.elapsed_ms < 3800


@pytest.mark.parametrize(
    "exception,code,attempts",
    [(TimeoutError, "runtime-timeout", 1), (ConnectionRefusedError, "runtime-unavailable", 3)],
)
def test_connect_failure(server, monkeypatch, exception, code, attempts):
    def fail(conn):
        raise exception

    monkeypatch.setattr(http.client.HTTPConnection, "connect", fail)
    assert failure(server, code, sleep=lambda _: None).attempts == attempts
    assert not server.requests


@pytest.mark.parametrize(
    "command",
    [
        ("/bin/echo",),
        ("/usr/bin/false",),
        (sys.executable, "-c", "import sys; print('synthetic-test-sentinel'); sys.exit(1)"),
    ],
)
def test_key_failure(server, command):
    server.settings = replace(server.settings, token_command=command)
    error = failure(server, "runtime-unavailable")
    assert not server.requests and error.attempts == 0
    assert error.usage is error.finish_reason is error.model is None


def test_key_timeout(server, monkeypatch):
    def fail(*args, **kwargs):
        assert kwargs["timeout"] == 60
        raise subprocess.TimeoutExpired(args, 60, output=KEY)

    monkeypatch.setattr(subprocess, "run", fail)
    assert failure(server, "runtime-unavailable").attempts == 0
    assert not server.requests


def test_connect_deadline(server, monkeypatch):
    server.settings = replace(server.settings, timeout_s=1)

    def connect(conn):
        conn.sock, peer = socket.socketpair()
        with peer:
            conn.sock.settimeout(3)
            conn.sock.recv(1)

    monkeypatch.setattr(http.client.HTTPConnection, "connect", connect)
    error = failure(server, "runtime-timeout")
    assert error.attempts == 1 and 900 <= error.elapsed_ms < 2000


def test_key_env(monkeypatch):
    allowed = [
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "HOME",
        "USER",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
    ]
    env = {name: "fixture" for name in allowed}
    run = subprocess.run

    def check_env(*args, **kwargs):
        assert kwargs["env"] == env
        return run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", check_env)
    assert read_key(("/bin/echo", KEY), dict(env, OTHER="ignore")) == KEY


BASE = "AICOMPOSEKIT_LLM_BASE_URL"
COMMAND = "AICOMPOSEKIT_TOKEN_COMMAND"
PROVIDER = "AICOMPOSEKIT_LLM_PROVIDER_ID"
LIMIT = "AICOMPOSEKIT_MODEL_OUTPUT_LIMIT"
TIMEOUT = "AICOMPOSEKIT_MODEL_TIMEOUT_S"
ENV = {BASE: "https://example.invalid/v1", COMMAND: "reader 'one two'", PROVIDER: "example"}


def test_settings():
    assert ModelSettings.from_env(ENV) == ModelSettings(
        ENV[BASE], ("reader", "one two"), "example", 16000, 900
    )
    assert ModelSettings.from_env(dict(ENV, **{LIMIT: "32000", TIMEOUT: "3600"})) == ModelSettings(
        ENV[BASE], ("reader", "one two"), "example", 32000, 3600
    )


@pytest.mark.parametrize(
    "name,value",
    [
        (BASE, None),
        (BASE, "ftp://example.invalid"),
        (BASE, "http://"),
        (BASE, "https://user@example.invalid"),
        (BASE, "http://example.invalid?"),
        (BASE, "https://example.invalid#x"),
        (BASE, "https://example.invalid:99999"),
        (COMMAND, None),
        (COMMAND, "  "),
        (COMMAND, "'"),
        (PROVIDER, None),
        (PROVIDER, "  "),
        (LIMIT, "1.5"),
        (LIMIT, "0"),
        (LIMIT, "32001"),
        (TIMEOUT, "x"),
        (TIMEOUT, "0"),
        (TIMEOUT, "3601"),
    ],
)
def test_bad_settings(name, value):
    env = dict(ENV)
    if value is None:
        del env[name]
    else:
        env[name] = value
    with pytest.raises(ModelError) as caught:
        ModelSettings.from_env(env)
    error = caught.value
    assert error.code == "runtime-unavailable" and name in error.detail
    assert error.attempts == 0 and error.attempt_log == ()


@pytest.mark.skipif(os.getenv("AICOMPOSEKIT_TEST_LLM") != "1", reason="requires explicit model opt-in")
@pytest.mark.parametrize(
    "model,variant",
    [
        pytest.param("qwen3:1.7b-local", "", marks=pytest.mark.llm_basic),
        *[
            pytest.param("glm-5.4", variant, marks=pytest.mark.llm_integration)
            for variant in ("low", "high", "max")
        ],
    ],
)
def test_real_model(model, variant, monkeypatch):
    settings = ModelSettings.from_env()
    assert settings.provider_id == ("zhipuai-coding-plan" if variant else "local")
    if not variant:
        assert settings.base_url.rstrip("/") == "http://127.0.0.1:11439/v1"
        assert settings.output_limit >= 16000
    original_loads = json.loads
    observed = {}

    def capture(raw, **kwargs):
        data = original_loads(raw, **kwargs)
        if isinstance(data, dict) and data.get("choices"):
            message = data["choices"][0]["message"]
            observed["usage"] = data.get("usage")
            observed["reasoning_fields"] = [
                name for name in ("reasoning_content", "reasoning") if message.get(name)
            ]
            if (message.get("content") or "").lstrip().startswith("<think>"):
                observed["reasoning_fields"].append("content")
        return data

    monkeypatch.setattr(json, "loads", capture)
    result = HttpModel(settings).complete(
        ModelRequest("Answer briefly.", "What is 1+1?", model, 16000, variant)
    )
    print(
        f"model_sent={model} reasoning_effort={variant or 'default'} elapsed_ms={result.elapsed_ms} "
        f"finish_reason={result.finish_reason} model={result.model} usage={observed['usage']} "
        f"reasoning_fields={observed['reasoning_fields']} reasoning_chars={result.reasoning_chars}"
    )
    assert result.finish_reason == "stop"
    assert result.text and not result.text.startswith("<think>")
    assert [attempt.result for attempt in result.attempt_log] == ["ok"]


@pytest.mark.parametrize(
    "variant,invalid_number",
    [("", None), ("low", None), ("high", None), ("max", None), ("low", "NaN"), ("low", "1e999")],
)
def test_real_model_capture(monkeypatch, capsys, variant, invalid_number):
    settings = ModelSettings(
        "http://127.0.0.1:11439/v1",
        ("/bin/echo", KEY),
        "zhipuai-coding-plan" if variant else "local",
        16000,
        10,
    )
    monkeypatch.setattr(ModelSettings, "from_env", lambda: settings)
    response = completion("2", reasoning_content="abc")
    response["usage"] = {"prompt_tokens": 7}
    if invalid_number:
        response["extra"] = float(invalid_number)
    body = json.dumps(response).replace("Infinity", "1e999").encode()
    client, peer = socket.socketpair()
    with client, peer:
        peer.sendall(reply(body))
        monkeypatch.setattr(http.client.HTTPConnection, "connect", lambda conn: setattr(conn, "sock", client))
        if invalid_number:
            with pytest.raises(ModelError) as caught:
                test_real_model("glm-5.4", variant, monkeypatch)
            assert caught.value.code == "runtime-failed"
            return
        test_real_model("glm-5.4" if variant else "qwen3:1.7b-local", variant, monkeypatch)
    output = capsys.readouterr().out
    assert "usage={'prompt_tokens': 7}" in output
    assert "reasoning_fields=['reasoning_content'] reasoning_chars=3" in output


@pytest.mark.parametrize(
    "content,expected,count",
    [
        ("answer", "answer", 0),
        ("<think>x</think>ok", "ok", 16),
    ],
)
def test_blank_reasoning(server, content, expected, count):
    server.responses.append(reply(completion(content, reasoning="  ")))
    result = HttpModel(server.settings).complete(REQUEST)
    assert (result.text, result.reasoning_chars) == (expected, count)


@pytest.mark.parametrize(
    "status,body,code,provider_code",
    [
        (400, b'{"error":{"code":1261}}', "model-input-too-large", "1261"),
        (403, b"partia", "runtime-rejected", None),
        (403, b"partia synthetic-test-sentinel", "runtime-rejected", None),
    ],
)
def test_interrupted_rejection(server, status, body, code, provider_code):
    server.responses.append(f"HTTP/1.1 {status} Test\r\nContent-Length: 99\r\n\r\n".encode() + body)
    error = failure(server, code)
    assert error.attempts == len(server.requests) == 1
    assert error.attempt_log[0].provider_code == provider_code
    assert str(status) in error.detail
    assert body.decode().replace(KEY, "[redacted]") in error.detail


def test_exact_backoff_boundary(server, monkeypatch):
    server.settings = replace(server.settings, timeout_s=3)
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(model, "time", SimpleNamespace(monotonic=lambda: clock.now))

    def respond(stream):
        clock.now = 1
        stream.write(reply({}, 500))

    server.responses.append(respond)
    waits = []
    error = failure(server, "runtime-timeout", sleep=waits.append)
    assert waits == []
    assert len(server.requests) == error.attempts == 1
    assert error.elapsed_ms == 1000
    assert error.attempt_log[0].status == 500
