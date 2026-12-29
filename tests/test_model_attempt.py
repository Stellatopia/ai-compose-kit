from types import SimpleNamespace

import pytest
from test_model_call import KEY, REQUEST, completion, reply

from ai_compose_kit import model
from ai_compose_kit.model import HttpModel, ModelError

pytest_plugins = ("test_model_call",)


@pytest.mark.parametrize("code", [1261, "1261"])
@pytest.mark.parametrize("key", [KEY, "1261"])
def test_input_limit_uses_original_code(server, monkeypatch, code, key):
    monkeypatch.setattr(model, "read_key", lambda _: key)
    server.responses.append(reply({"error": {"code": code}}, 400))
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings).complete(REQUEST)
    error = caught.value
    assert len(server.requests) == error.attempts == 1
    assert error.code == error.attempt_log[0].result == "model-input-too-large"
    assert error.attempt_log[0].provider_code == ("[redacted]" if key == "1261" else "1261")
    if key == "1261":
        assert key not in str(error)


@pytest.mark.parametrize(
    "elapsed, retry, expected",
    [
        (9, False, "runtime-unavailable"),
        (11, False, "runtime-timeout"),
        (11, True, "runtime-timeout"),
    ],
)
def test_failed_read_deadline(server, monkeypatch, elapsed, retry, expected):
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(model, "time", SimpleNamespace(monotonic=lambda: clock.now))
    if retry:
        server.responses.append(reply({"error": {"code": "busy"}}, 503))

    def read(_):
        if retry and not server.requests:
            return KEY
        clock.now = elapsed
        raise ModelError("runtime-unavailable", "Credential command failed")

    monkeypatch.setattr(model, "read_key", read)
    waits = []
    with pytest.raises(ModelError) as caught:
        HttpModel(server.settings, sleep=waits.append).complete(REQUEST)
    error = caught.value
    assert len(server.requests) == error.attempts == len(error.attempt_log) == int(retry)
    assert waits == ([2] if retry else [])
    if retry:
        first = error.attempt_log[0]
        assert (first.status, first.provider_code, first.result) == (503, "busy", "runtime-unavailable")
    assert error.code == expected


@pytest.mark.parametrize("status", [503, 429, 200, 403])
def test_interrupted_response(server, status):
    data = completion("interrupted")
    data["error"] = {"code": "busy"}
    partial = reply(data, status).replace(b"Content-Length: ", b"Content-Length: 1")
    server.responses.extend([partial, reply(completion())])
    waits = []
    client = HttpModel(server.settings, sleep=waits.append)
    if status == 403:
        with pytest.raises(ModelError) as caught:
            client.complete(REQUEST)
        result = caught.value
        assert result.code == "runtime-rejected"
        assert len(server.requests) == result.attempts == 1 and not waits
    else:
        result = client.complete(REQUEST)
        assert len(server.requests) == result.attempts == 2 and waits == [2]
        assert result.text == "answer"
        assert result.attempt_log[1].result == "ok"
        assert result.attempt_log[0].result == "runtime-unavailable"
    first = result.attempt_log[0]
    assert (first.status, first.provider_code) == (status, "busy")
