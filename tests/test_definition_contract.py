"""AI-F16 component/CLI contract candidate; product implementation must not define its oracle."""

import copy
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "specs" / "agent-definition" / "fixtures"
BUNDLE = (FIXTURES / "bundle-v1.json").read_bytes()
NATIVE = (FIXTURES / "opencode-v2.json").read_bytes()
GOLDEN = b'{"definition_id":"ack-reviewer","harness":{"id":"opencode","version":"2.5.0"},"name":"Example Reviewer","native_config":{"description":"Reviews synthetic examples.","mode":"subagent","model":"example-provider/example-model","permissions":[{"action":"*","effect":"deny","resource":"*"}],"steps":8,"system":"Report findings without executing tools."},"revision":1,"schema_version":1}\n'


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode() + b"\n"


def variant(field, value, *, native=False):
    obj = json.loads(BUNDLE)
    target = obj["native_config"] if native else obj
    target[field] = value
    return encode(obj)


@pytest.fixture
def api():
    return importlib.import_module("ai_compose_kit.definition")


@pytest.fixture
def error():
    return importlib.import_module("ai_compose_kit.errors").DefinitionError


def test_fixture_oracle():
    # Independent fixture check, not product verification.
    bundle = json.loads(BUNDLE)
    assert encode(bundle) == GOLDEN
    assert json.loads(NATIVE) == {"agents": {"ack-reviewer": bundle["native_config"]}}


def test_canonical_and_native_round_trip(api, monkeypatch):
    monkeypatch.setenv("AICOMPOSEKIT_DATABASE_URL", "synthetic-invalid-connection")
    assert api.validate_bundle(BUNDLE) == GOLDEN
    assert api.validate_bundle(GOLDEN) == GOLDEN
    assert api.import_native(NATIVE, name="Example Reviewer", revision=1) == GOLDEN
    assert api.export_native(GOLDEN) == encode(json.loads(NATIVE))


@pytest.mark.parametrize("field,value", [
    ("schema_version", True), ("revision", False), ("revision", 0),
    ("revision", 2147483648), ("definition_id", "ack-"), ("definition_id", "ack-A"),
    ("definition_id", "ack-" + "a" * 60), ("name", ""), ("name", " "),
    ("name", "a" * 129), ("instance_id", "synthetic"), ("api_key", "sentinel-not-a-secret"),
    ("harness", {"id": "opencode", "version": "2.5.0", "other": True}),
])
def test_invalid_envelope(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("field,value", [
    ("schema_version", 2),
    ("harness", {"id": "other", "version": "1.0.0"}),
    ("harness", {"id": "opencode", "version": "1.19.6"}),
])
def test_unsupported_version(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value))
    assert raised.value.code == "UNSUPPORTED_VERSION"


@pytest.mark.parametrize("payload", [
    b"[]", b"null", b"\xef\xbb\xbf" + BUNDLE, b"\xff", BUNDLE + b"{}",
    GOLDEN.replace(b'"revision":1', b'"revision":1,"revision":1'),
    GOLDEN.replace(b'"steps":8', b'"steps":8,"steps":9'),
    GOLDEN.replace(b'"steps":8', b'"steps":NaN'),
    GOLDEN.replace(b'"steps":8', b'"steps":Infinity'),
    GOLDEN.replace(b'Example Reviewer', b'\\ud800'),
    GOLDEN.replace(b'Example Reviewer', b'\\u0000'),
])
def test_invalid_serialization(api, error, payload):
    with pytest.raises(error) as raised:
        api.validate_bundle(payload)
    assert raised.value.code == "INVALID_INPUT"


def test_document_size(api, error):
    padded = GOLDEN + b" " * (262144 - len(GOLDEN))
    assert api.validate_bundle(padded) == GOLDEN
    with pytest.raises(error) as raised:
        api.validate_bundle(padded + b" ")
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("field,value", [
    ("revision", 2147483647), ("definition_id", "ack-" + "a" * 59),
    ("name", "知" * 128),
])
def test_envelope_inclusive_bounds(api, field, value):
    data = variant(field, value)
    assert api.validate_bundle(data) == data


@pytest.mark.parametrize("field,value", [
    ("mode", "primary"), ("mode", "subagent"), ("mode", "all"),
    ("description", "a" * 1024), ("system", "a" * 65536),
    ("steps", 1), ("steps", 1000), ("disabled", True), ("hidden", False),
    ("color", "#12Ab34"), ("model", "p/org/m#low"),
    ("model", {"providerID": "p", "model": "org/m", "variant": "low"}),
    ("permissions", []),
    ("permissions", [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "shell", "resource": "*", "effect": "ask"},
        {"action": "read", "resource": "*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "deny"},
    ]),
])
def test_native_values_preserved(api, field, value):
    data = variant(field, value, native=True)
    assert api.validate_bundle(data) == data
    native = api.export_native(data)
    assert json.loads(native)["agents"]["ack-reviewer"][field] == value
    assert api.import_native(native, name="Example Reviewer", revision=1) == data


@pytest.mark.parametrize("field,value", [
    ("mode", "invalid"), ("description", ""), ("description", "a" * 1025),
    ("system", " "), ("system", "a" * 65537), ("steps", 0), ("steps", 1001),
    ("steps", True), ("disabled", "true"), ("hidden", 1), ("color", "red"),
    ("model", "missing-provider"), ("model", "p//m"), ("model", "p/m#"),
    ("model", "p/m#low#high"), ("model", "https://example.test/m"),
    ("model", {"providerID": "p", "model": "m", "variant": None}),
    ("model", {"providerID": "p", "model": "m", "key": "sentinel-not-a-secret"}),
    ("permissions", {}), ("permissions", [{"action": "*", "resource": "*", "effect": "invalid"}]),
    ("permissions", [{"action": "", "resource": "*", "effect": "deny"}]),
    ("permissions", [{"action": "*", "resource": "*", "effect": "deny", "extra": True}]),
    ("request", {}), ("provider", {}), ("mcp", {}), ("tools", {}),
    ("prompt", "legacy"), ("permission", {}),
])
def test_invalid_native_fields(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value, native=True))
    assert raised.value.code == "INVALID_INPUT"
    assert "sentinel-not-a-secret" not in str(raised.value)


@pytest.mark.parametrize("field", ["model", "steps"])
def test_optional_native_fields(api, field):
    obj = json.loads(BUNDLE)
    del obj["native_config"][field]
    data = encode(obj)
    assert api.validate_bundle(data) == data


def test_native_document_scope(api, error):
    doc = json.loads(NATIVE)
    bad = copy.deepcopy(doc)
    bad["agents"]["ack-other"] = doc["agents"]["ack-reviewer"]
    for payload in (encode(bad), encode({**doc, "providers": {}}), b"// comment\n" + NATIVE):
        with pytest.raises(error) as raised:
            api.import_native(payload, name="Example Reviewer", revision=1)
        assert raised.value.code == "INVALID_INPUT"


def cli(*args):
    env = os.environ.copy()
    env.pop("AICOMPOSEKIT_DATABASE_URL", None)
    env.pop("AICOMPOSEKIT_MIGRATION_URL", None)
    return subprocess.run(
        [sys.executable, "-m", "ai_compose_kit", *args],
        cwd=ROOT, env=env, capture_output=True, timeout=15, check=False,
    )


def test_cli_validate_without_database():
    result = cli("validate", str(FIXTURES / "bundle-v1.json"))
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"status": "validated"}
    assert result.stderr == b""


def test_cli_invalid_input_and_usage(tmp_path):
    secret = "sentinel-not-a-secret"
    path = tmp_path / "invalid.json"
    path.write_bytes(variant("api_key", secret))
    for args, code in [
        (("validate", str(path)), "INVALID_INPUT"),
        (("validate", str(tmp_path / ("missing-" + secret))), "IO_ERROR"),
        (("unknown-" + secret,), "USAGE"),
    ]:
        result = cli(*args)
        assert result.returncode == (4 if code == "IO_ERROR" else 2)
        assert result.stdout == b""
        assert json.loads(result.stderr) == {"error": code}
        assert secret.encode() not in result.stderr
