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


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("revision", False),
        ("revision", 0),
        ("revision", 2147483648),
        ("definition_id", "ack-"),
        ("definition_id", "ack-A"),
        ("definition_id", "ack-" + "a" * 60),
        ("name", ""),
        ("name", " "),
        ("name", "a" * 129),
        ("instance_id", "synthetic"),
        ("api_key", "sentinel-not-a-secret"),
        ("harness", {"id": "opencode", "version": "2.5.0", "other": True}),
    ],
)
def test_invalid_envelope(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", 2),
        ("harness", {"id": "other", "version": "1.0.0"}),
        ("harness", {"id": "opencode", "version": "1.19.6"}),
    ],
)
def test_unsupported_version(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value))
    assert raised.value.code == "UNSUPPORTED_VERSION"


@pytest.mark.parametrize(
    "payload",
    [
        b"[]",
        b"null",
        b"\xef\xbb\xbf" + BUNDLE,
        b"\xff",
        BUNDLE + b"{}",
        GOLDEN.replace(b'"revision":1', b'"revision":1,"revision":1'),
        GOLDEN.replace(b'"steps":8', b'"steps":8,"steps":9'),
        GOLDEN.replace(b'"steps":8', b'"steps":NaN'),
        GOLDEN.replace(b'"steps":8', b'"steps":Infinity'),
        GOLDEN.replace(b"Example Reviewer", b"\\ud800"),
        GOLDEN.replace(b"Example Reviewer", b"\\u0000"),
    ],
)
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


@pytest.mark.parametrize(
    "field,value",
    [
        ("revision", 2147483647),
        ("definition_id", "ack-" + "a" * 59),
        ("name", "知" * 128),
    ],
)
def test_envelope_inclusive_bounds(api, field, value):
    data = variant(field, value)
    assert api.validate_bundle(data) == data


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "primary"),
        ("mode", "subagent"),
        ("mode", "all"),
        ("description", "a" * 1024),
        ("system", "a" * 65536),
        ("steps", 1),
        ("steps", 1000),
        ("disabled", True),
        ("hidden", False),
        ("color", "#12Ab34"),
        ("model", "p/org/m#low"),
        ("model", {"providerID": "p", "model": "org/m", "variant": "low"}),
        ("permissions", []),
        (
            "permissions",
            [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": "read", "resource": "*", "effect": "allow"},
                {"action": "shell", "resource": "*", "effect": "ask"},
                {"action": "read", "resource": "*", "effect": "deny"},
                {"action": "read", "resource": "*", "effect": "deny"},
            ],
        ),
    ],
)
def test_native_values_preserved(api, field, value):
    data = variant(field, value, native=True)
    assert api.validate_bundle(data) == data
    native = api.export_native(data)
    assert json.loads(native)["agents"]["ack-reviewer"][field] == value
    assert api.import_native(native, name="Example Reviewer", revision=1) == data


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "invalid"),
        ("description", ""),
        ("description", "a" * 1025),
        ("system", " "),
        ("system", "a" * 65537),
        ("steps", 0),
        ("steps", 1001),
        ("steps", True),
        ("disabled", "true"),
        ("hidden", 1),
        ("color", "red"),
        ("model", "missing-provider"),
        ("model", "p//m"),
        ("model", "p/m#"),
        ("model", "p/m#low#high"),
        ("model", "https://example.test/m"),
        ("model", {"providerID": "p", "model": "m", "variant": None}),
        ("model", {"providerID": "p", "model": "m", "key": "sentinel-not-a-secret"}),
        ("permissions", {}),
        ("permissions", [{"action": "*", "resource": "*", "effect": "invalid"}]),
        ("permissions", [{"action": "", "resource": "*", "effect": "deny"}]),
        ("permissions", [{"action": "*", "resource": "*", "effect": "deny", "extra": True}]),
        ("request", {}),
        ("provider", {}),
        ("mcp", {}),
        ("tools", {}),
        ("prompt", "legacy"),
        ("permission", {}),
    ],
)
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
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=15,
        check=False,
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


def sized(target):
    """Valid bundle whose canonical form (trailing LF included) is exactly ``target`` bytes."""
    obj = json.loads(BUNDLE)
    rule = {"action": "*", "resource": "*", "effect": "deny"}
    step = len(b"," + json.dumps(rule, separators=(",", ":"), sort_keys=True).encode())
    extra_rules = (target - len(encode(obj))) // step
    obj["native_config"]["permissions"].extend(dict(rule) for _ in range(extra_rules))
    obj["native_config"]["description"] += "a" * (target - len(encode(obj)))
    assert len(encode(obj)) == target
    return obj


def test_canonical_byte_expansion_at_bound(api, error):
    exact = sized(262144)
    exact_bytes = encode(exact)
    assert len(exact_bytes) == 262144
    assert api.validate_bundle(exact_bytes) == exact_bytes
    # Compact valid JSON at exactly 262144 bytes without trailing LF expands to 262145 canonical bytes.
    expanded = sized(262145)
    compact = encode(expanded)[:-1]
    assert len(compact) == 262144 and not compact.endswith(b"\n")
    with pytest.raises(error) as raised:
        api.validate_bundle(compact)
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "field",
    [
        "schema_version",
        "definition_id",
        "revision",
        "name",
        "harness",
        "native_config",
    ],
)
def test_missing_required_envelope_field(api, error, field):
    obj = json.loads(BUNDLE)
    del obj[field]
    with pytest.raises(error) as raised:
        api.validate_bundle(encode(obj))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("field", ["description", "system", "mode", "permissions"])
def test_missing_required_native_field(api, error, field):
    obj = json.loads(BUNDLE)
    del obj["native_config"][field]
    with pytest.raises(error) as raised:
        api.validate_bundle(encode(obj))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "1"),
        ("schema_version", 1.0),
        ("schema_version", None),
        ("schema_version", [1]),
        ("revision", "1"),
        ("revision", 1.5),
        ("revision", None),
        ("definition_id", None),
        ("definition_id", 1),
        ("name", None),
        ("name", 5),
        ("name", ["x"]),
        ("native_config", None),
        ("native_config", "opencode"),
        ("native_config", []),
        ("harness", None),
        ("harness", "opencode"),
        ("harness", ["opencode"]),
        ("harness", {"id": "opencode"}),
        ("harness", {"id": 2, "version": "2.5.0"}),
        ("harness", {"id": "opencode", "version": 2.5}),
        ("harness", {"id": "opencode", "version": ""}),
        ("harness", {"id": "opencode", "version": "   "}),
        ("harness", {"id": "opencode", "version": None}),
        ("harness", {"id": None, "version": "2.5.0"}),
    ],
)
def test_incorrect_scalar_and_discriminator_types(api, error, field, value):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant(field, value))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "unsupported_field,unsupported_value",
    [
        ("schema_version", 2),
        ("harness", {"id": "other", "version": "1.0.0"}),
        ("harness", {"id": "opencode", "version": "1.19.6"}),
    ],
)
@pytest.mark.parametrize(
    "bad_field,bad_value",
    [
        ("revision", 0),
        ("definition_id", "invalid"),
        ("name", ""),
        ("native_config", "not-an-object"),
        ("extra_field", True),
    ],
)
def test_malformed_envelope_takes_precedence_over_unsupported(
    api, error, unsupported_field, unsupported_value, bad_field, bad_value
):
    obj = json.loads(BUNDLE)
    obj[unsupported_field] = unsupported_value
    obj[bad_field] = bad_value
    with pytest.raises(error) as raised:
        api.validate_bundle(encode(obj))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "harness",
    [
        {"id": "other", "version": "1.0.0", "extra": 1},
        {"id": "opencode", "version": "1.19.6", "extra": 1},
        {"id": "", "version": "2.5.0"},
        {"id": "   ", "version": "2.5.0"},
    ],
)
def test_malformed_discriminator_is_not_a_version_error(api, error, harness):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant("harness", harness))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "model",
    [
        "p/" + "a" * 254,
        "p/m#" + "a" * 252,
        {"providerID": "p", "model": "a" * 254},
        {"providerID": "p", "model": "m", "variant": "a" * 252},
        {"providerID": "p", "model": "org/m"},
    ],
)
def test_model_reference_exact_bound(api, model):
    data = variant("model", model, native=True)
    assert api.validate_bundle(data) == data
    native = api.export_native(data)
    assert json.loads(native)["agents"]["ack-reviewer"]["model"] == model


@pytest.mark.parametrize(
    "model",
    [
        "p/" + "a" * 255,
        "p/m#" + "a" * 253,
        {"providerID": "p", "model": "a" * 255},
        {"providerID": "p", "model": "m", "variant": "a" * 253},
        "p/m/ ",
        " p/m",
        "p/m ",
        "p/m#low ",
        "/m",
        "p/",
        "p/m/",
        "p/a//b",
        {"providerID": "", "model": "m"},
        {"providerID": "p", "model": ""},
        {"providerID": "p", "model": "m", "variant": ""},
        {"providerID": "p/x", "model": "m"},
        {"providerID": "p", "model": "m#low"},
        {"providerID": "p", "model": "m", "variant": "a/b"},
        {"providerID": 1, "model": "m"},
        {"providerID": "p", "model": 1},
        {"providerID": "p", "model": "m", "variant": 1},
        {"providerID": "p"},
        {"model": "m"},
    ],
)
def test_model_reference_past_bound_and_malformed(api, error, model):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant("model", model, native=True))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("color", ["#000000", "#Ff00aA"])
def test_valid_hex_color_preserved(api, color):
    data = variant("color", color, native=True)
    assert api.validate_bundle(data) == data


@pytest.mark.parametrize("color", ["#12345", "#1234567", "#12345g", "123456", "", 123456, None])
def test_invalid_color_rejected(api, error, color):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant("color", color, native=True))
    assert raised.value.code == "INVALID_INPUT"


def test_permission_whitespace_and_spelling_preserved(api):
    rules = [
        {"action": "read file", "resource": "docs/my spec.md", "effect": "allow"},
        {"action": " read ", "resource": " *", "effect": "ask"},
    ]
    data = variant("permissions", rules, native=True)
    assert api.validate_bundle(data) == data
    assert json.loads(api.export_native(data))["agents"]["ack-reviewer"]["permissions"] == rules


@pytest.mark.parametrize(
    "permissions",
    [
        [None],
        [[]],
        ["*"],
        [1],
        [{}],
        [{"action": "*", "resource": "*"}],
        [{"action": "*", "effect": "deny"}],
        [{"resource": "*", "effect": "deny"}],
        [{"action": 1, "resource": "*", "effect": "deny"}],
        [{"action": None, "resource": "*", "effect": "deny"}],
        [{"action": {"*": True}, "resource": "*", "effect": "deny"}],
        [{"action": "*", "resource": "", "effect": "deny"}],
        [{"action": "*", "resource": None, "effect": "deny"}],
        [{"action": "*", "resource": ["*"], "effect": "deny"}],
        [{"action": "*", "resource": 5, "effect": "deny"}],
        [{"action": "*", "resource": "*", "effect": 1}],
        [{"action": "*", "resource": "*", "effect": None}],
        [{"action": "*", "resource": "*", "effect": True}],
        [{"action": "*", "resource": "*", "effect": "DENY"}],
    ],
)
def test_nested_permission_shape_negatives(api, error, permissions):
    with pytest.raises(error) as raised:
        api.validate_bundle(variant("permissions", permissions, native=True))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "old,new",
    [
        (b'"resource":"*"', b'"resource":"\\u0000"'),
        (b'"resource":"*"', b'"resource":"\\ud800"'),
        (b'"action":"*"', b'"action":"\\u0000"'),
        (b'"action":"*"', b'"action":"\\udfff"'),
        (b'"effect":"deny"', b'"effect":"deny","effect":"allow"'),
    ],
)
def test_permission_strings_and_duplicate_keys_rejected(api, error, old, new):
    with pytest.raises(error) as raised:
        api.validate_bundle(GOLDEN.replace(old, new))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "payload,name,revision",
    [
        (b"{}", "Example Reviewer", 1),
        (b'{"agents":{}}', "Example Reviewer", 1),
        (b'{"agents":[]}', "Example Reviewer", 1),
        (NATIVE.replace(b"ack-reviewer", b"bad-id"), "Example Reviewer", 1),
        (NATIVE, "", 1),
        (NATIVE, "   ", 1),
        (NATIVE, "a" * 129, 1),
        (NATIVE, "Example Reviewer", 0),
        (NATIVE, "Example Reviewer", True),
        (NATIVE, "Example Reviewer", 2147483648),
    ],
)
def test_import_native_invalid_arguments_and_root(api, error, payload, name, revision):
    with pytest.raises(error) as raised:
        api.import_native(payload, name=name, revision=revision)
    assert raised.value.code == "INVALID_INPUT"


def test_import_native_canonical_bound_overflow(api, error):
    # Native document fits 256 KiB alone, but wrapping with the envelope pushes canonical bytes past 256 KiB.
    obj = sized(262144)
    obj["name"] = "a" * 128
    native = encode({"agents": {"ack-reviewer": obj["native_config"]}})
    assert len(native) <= 262144
    with pytest.raises(error) as raised:
        api.import_native(native, name="a" * 128, revision=1)
    assert raised.value.code == "INVALID_INPUT"


def test_export_native_validates_input(api, error):
    with pytest.raises(error) as raised:
        api.export_native(variant("schema_version", 2))
    assert raised.value.code == "UNSUPPORTED_VERSION"
    with pytest.raises(error) as raised:
        api.export_native(variant("revision", 0))
    assert raised.value.code == "INVALID_INPUT"


def test_definition_references_are_isolated_and_reject_bindings(api, error):
    rev1 = api.validate_bundle(BUNDLE)
    rev2 = api.validate_bundle(variant("revision", 2))
    assert rev1 != rev2
    assert json.loads(rev1)["revision"] == 1
    assert json.loads(rev2)["revision"] == 2
    assert api.export_native(rev1) == api.export_native(rev2)
    for bad in ("tenant_id", "bindings", "token"):
        with pytest.raises(error) as raised:
            api.validate_bundle(variant(bad, "sentinel-not-a-secret"))
        assert raised.value.code == "INVALID_INPUT"
        assert "sentinel-not-a-secret" not in str(raised.value)


@pytest.mark.parametrize(
    "args",
    [
        ("list",),
        ("list", "--after-id", "ack-sentinel", "--after-revision", "1"),
        ("export-bundle", "--id", "ack-reviewer", "--revision", "1"),
        ("export-native", "--id", "ack-reviewer", "--revision", "1"),
        ("import-bundle", str(FIXTURES / "bundle-v1.json")),
        (
            "import-native",
            "--name",
            "Example Reviewer",
            "--revision",
            "1",
            str(FIXTURES / "opencode-v2.json"),
        ),
    ],
)
def test_cli_store_commands_require_runtime_configuration(args):
    # Database-free: missing AICOMPOSEKIT_DATABASE_URL produces sanitized STORAGE_ERROR.
    result = cli(*args)
    assert result.returncode == 4
    assert result.stdout == b""
    assert json.loads(result.stderr) == {"error": "STORAGE_ERROR"}
    assert b"ack-sentinel" not in result.stderr


def test_cli_list_incomplete_cursor_sanitized():
    secret = "sentinel-not-a-secret"
    for args in (
        ("list", "--after-id", secret),
        ("list", "--after-revision", "1"),
    ):
        result = cli(*args)
        assert result.returncode == 2
        assert result.stdout == b""
        assert json.loads(result.stderr)["error"] in ("INVALID_INPUT", "USAGE")
        assert secret.encode() not in result.stderr


def test_cli_validation_ignores_database_environment():
    env = os.environ.copy()
    env["AICOMPOSEKIT_DATABASE_URL"] = "synthetic-invalid-connection"
    env.pop("AICOMPOSEKIT_MIGRATION_URL", None)
    result = subprocess.run(
        [sys.executable, "-m", "ai_compose_kit", "validate", str(FIXTURES / "bundle-v1.json")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"status": "validated"}
    assert result.stderr == b""


@pytest.mark.parametrize(
    "args",
    [
        ("list", "--limit", "9" * 5000),
        ("list", "--after-id", "ack-reviewer", "--after-revision", "9" * 5000),
        (
            "import-native",
            "--name",
            "Example Reviewer",
            "--revision",
            "9" * 5000,
            str(FIXTURES / "opencode-v2.json"),
        ),
        ("export-bundle", "--id", "ack-reviewer", "--revision", "9" * 5000),
        ("export-native", "--id", "ack-reviewer", "--revision", "-" + "9" * 5000),
    ],
)
def test_cli_overlong_integer_conversion_is_sanitized(args, monkeypatch):
    # F16-CP6-R01: exercise the actual process parser with Python's default digit limit.
    monkeypatch.setenv("PYTHONINTMAXSTRDIGITS", "4300")
    result = cli(*args)
    assert result.returncode == 2
    assert result.stdout == b""
    assert result.stderr == b'{"error":"USAGE"}\n'
