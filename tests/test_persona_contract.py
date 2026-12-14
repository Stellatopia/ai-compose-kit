"""AI-F17 Persona component/CLI protected baseline candidate.

Product implementation must not define its oracle: expected bytes and
negative variants are written here independently of ``ai_compose_kit.persona``.
Until the baseline is approved the operations are rejecting seams, so every
behavioral case is expected to be Red for the behavior it names.
"""

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "specs" / "persona" / "fixtures"
PERSONA = (FIXTURES / "persona-v1.json").read_bytes()
BUNDLE = (ROOT / "specs" / "agent-definition" / "fixtures" / "bundle-v1.json").read_bytes()
# Independent literal oracle for the fixture, including the renderer-owned final LF.
RENDERED = (
    b"Role:\nReviewer\n\nObjectives:\n- Check evidence\n- Keep {{x}} literal\n"
    b"\nInteraction Guidance:\n- State uncertainty\n"
)
MAX_RENDERED = 65536
MAX_CANONICAL = 262144


def encode(obj, *, sort_keys=True):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=sort_keys).encode("utf-8")


def document(**changes):
    obj = json.loads(PERSONA)
    obj.update(changes)
    for key, value in list(obj.items()):
        if value is None:
            del obj[key]
    return encode(obj)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"


@pytest.fixture
def persona():
    return importlib.import_module("ai_compose_kit.persona")


@pytest.fixture
def error():
    return importlib.import_module("ai_compose_kit.errors").DefinitionError


def cli(*args):
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("AICOMPOSEKIT_"):
            env.pop(key, None)
    return subprocess.run(
        [sys.executable, "-m", "ai_compose_kit", *args],
        cwd=ROOT, env=env, capture_output=True, timeout=15, check=False,
    )


# ---- F17-T01 ---------------------------------------------------------------

def test_literal_render_oracle(persona):
    assert persona.render_persona(PERSONA) == RENDERED


# ---- F17-T02 ---------------------------------------------------------------

def test_guidance_absent_and_empty_are_identical_and_text_is_literal(persona):
    without = persona.render_persona(document(interaction_guidance=None))
    empty = persona.render_persona(document(interaction_guidance=[]))
    assert without == empty == b"Role:\nReviewer\n\nObjectives:\n- Check evidence\n- Keep {{x}} literal\n"
    literal = persona.render_persona(encode({
        "schema_version": 1,
        "role": "  Rôle\nsecond line  ",
        "objectives": ["\tkeep spacing", "line one\nline two\n", "{{ template }} ${not_resolved}"],
    }))
    assert literal == (
        b"Role:\n  R\xc3\xb4le\nsecond line  \n\nObjectives:\n"
        b"- \tkeep spacing\n- line one\nline two\n\n- {{ template }} ${not_resolved}\n"
    )
    assert persona.render_persona(PERSONA) == persona.render_persona(bytes(PERSONA))


# ---- F17-T03 ---------------------------------------------------------------

@pytest.mark.parametrize("label,payload,code", [
    ("carriage-return", document(role="Review\rer"), "INVALID_INPUT"),
    ("blank-role", document(role="   "), "INVALID_INPUT"),
    ("blank-objective", document(objectives=["ok", ""]), "INVALID_INPUT"),
    ("blank-guidance-item", document(interaction_guidance=[" "]), "INVALID_INPUT"),
    ("no-objectives", document(objectives=[]), "INVALID_INPUT"),
    ("role-not-string", document(role=7), "INVALID_INPUT"),
    ("objectives-not-array", document(objectives="one"), "INVALID_INPUT"),
    ("objective-not-string", document(objectives=["ok", 1]), "INVALID_INPUT"),
    ("guidance-not-array", document(interaction_guidance="be brief"), "INVALID_INPUT"),
    ("schema-boolean", document(schema_version=True), "INVALID_INPUT"),
    ("unknown-key", document(template_engine="jinja2"), "INVALID_INPUT"),
    ("missing-role", encode({"schema_version": 1, "objectives": ["x"]}), "INVALID_INPUT"),
    ("duplicate-key", b'{"schema_version":1,"role":"A","role":"B","objectives":["x"]}', "INVALID_INPUT"),
    ("invalid-utf8", b'{"schema_version":1,"role":"\xff","objectives":["x"]}', "INVALID_INPUT"),
    ("bom", b"\xef\xbb\xbf" + PERSONA, "INVALID_INPUT"),
    ("surrogate", b'{"schema_version":1,"role":"\\ud800","objectives":["x"]}', "INVALID_INPUT"),
    ("nul", b'{"schema_version":1,"role":"a\\u0000b","objectives":["x"]}', "INVALID_INPUT"),
    ("oversized", document(role="a" * 262144), "INVALID_INPUT"),
    ("not-json", b"role: reviewer", "INVALID_INPUT"),
    ("schema-2", document(schema_version=2), "UNSUPPORTED_VERSION"),
    # Shape errors take precedence over the unsupported version.
    ("schema-2-with-bad-shape", document(schema_version=2, role=""), "INVALID_INPUT"),
])
def test_invalid_persona_documents(persona, error, label, payload, code):
    with pytest.raises(error) as raised:
        persona.render_persona(payload)
    assert raised.value.code == code


# ---- F17-T04 ---------------------------------------------------------------
# render = "Role:\n" + role + "\n\nObjectives:\n" + "- " + objective + "\n": 23 code points of grammar.

@pytest.mark.parametrize("extra", [0, 1])
def test_rendered_codepoint_bound(persona, error, extra):
    payload = document(role="R", objectives=["x" * (MAX_RENDERED - 23 - 1 + extra)])
    if extra == 0:
        rendered = persona.render_persona(payload)
        assert len(rendered.decode("utf-8")) == MAX_RENDERED
        assert rendered.endswith(b"x" * 10 + b"\n")
    else:
        with pytest.raises(error) as raised:
            persona.render_persona(payload)
        assert raised.value.code == "INVALID_INPUT"


# ---- F17-T05 ---------------------------------------------------------------

def test_apply_replaces_only_revision_and_system(persona):
    source = json.loads(BUNDLE)
    source["revision"] = 4
    source["native_config"]["permissions"] = [
        {"action": "read", "effect": "allow", "resource": "src/*"},
        {"action": "edit", "effect": "ask", "resource": "src/*"},
        {"action": "bash", "effect": "deny", "resource": "*"},
    ]
    bundle = encode(source) + b"\n"
    before_bundle, before_persona = bytes(bundle), bytes(PERSONA)
    result = persona.apply_persona(bundle, PERSONA, revision=5)
    expected = json.loads(bundle)
    expected["revision"] = 5
    expected["native_config"]["system"] = RENDERED.decode("utf-8")
    assert result == canonical(expected)
    assert bundle == before_bundle and PERSONA == before_persona
    assert json.loads(result)["native_config"]["permissions"] == source["native_config"]["permissions"]
    assert json.loads(result)["definition_id"] == source["definition_id"]
    assert json.loads(result)["name"] == source["name"]


# ---- F17-T06 ---------------------------------------------------------------

@pytest.mark.parametrize("label,revision", [
    ("boolean", True), ("equal", 4), ("lower", 3), ("zero", 0), ("float", 4.5), ("string", "5"),
])
def test_apply_rejects_invalid_revision(persona, error, label, revision):
    source = json.loads(BUNDLE)
    source["revision"] = 4
    with pytest.raises(error) as raised:
        persona.apply_persona(encode(source) + b"\n", PERSONA, revision=revision)
    assert raised.value.code == "INVALID_INPUT"


def test_apply_rejects_invalid_inputs(persona, error):
    source = json.loads(BUNDLE)
    source["revision"] = 4
    bundle = encode(source) + b"\n"
    with pytest.raises(error) as raised:
        persona.apply_persona(bundle, document(role=""), revision=9)
    assert raised.value.code == "INVALID_INPUT"
    with pytest.raises(error) as raised:
        persona.apply_persona(encode({"schema_version": 1}), PERSONA, revision=9)
    assert raised.value.code == "INVALID_INPUT"


def test_apply_enforces_canonical_byte_bound_beyond_codepoint_bound(persona, error):
    # One 4-byte code point as role and the rest as one objective: exactly 65536 rendered
    # code points, about 262 KiB of UTF-8, so the canonical bundle exceeds 256 KiB.
    glyph = "\U0001F600"
    payload = encode({
        "schema_version": 1,
        "role": glyph,
        "objectives": [glyph * (MAX_RENDERED - 23 - 1)],
    })
    assert len(payload) <= MAX_CANONICAL
    assert len(persona.render_persona(payload).decode("utf-8")) == MAX_RENDERED
    assert len(persona.render_persona(payload)) > MAX_CANONICAL - 400
    with pytest.raises(error) as raised:
        persona.apply_persona(BUNDLE, payload, revision=2)
    assert raised.value.code == "INVALID_INPUT"


# ---- F17-T07 ---------------------------------------------------------------

def test_cli_render_and_apply_without_database(tmp_path):
    persona_file = tmp_path / "persona.json"
    persona_file.write_bytes(PERSONA)
    rendered = cli("render-persona", str(persona_file))
    assert rendered.returncode == 0 and rendered.stderr == b""
    assert rendered.stdout == RENDERED

    bundle_file = str(ROOT / "specs" / "agent-definition" / "fixtures" / "bundle-v1.json")
    applied = cli("apply-persona", "--bundle", bundle_file, "--revision", "2", str(persona_file))
    assert applied.returncode == 0 and applied.stderr == b""
    expected = json.loads(BUNDLE)
    expected["revision"] = 2
    expected["native_config"]["system"] = RENDERED.decode("utf-8")
    assert applied.stdout == canonical(expected)


@pytest.mark.parametrize("label,args,code", [
    ("invalid-persona", ("render-persona", "SENTINEL"), "INVALID_INPUT"),
    ("lower-revision", ("apply-persona", "--bundle", "BUNDLE", "--revision", "1", "SENTINEL"), "INVALID_INPUT"),
    ("missing-bundle", ("apply-persona", "--bundle", "missing-SENTINEL", "--revision", "2", "SENTINEL"), "IO_ERROR"),
    ("revision-not-integer", ("apply-persona", "--bundle", "BUNDLE", "--revision", "1.5", "SENTINEL"), "USAGE"),
    ("missing-revision", ("apply-persona", "--bundle", "BUNDLE", "SENTINEL"), "USAGE"),
])
def test_cli_failures_are_sanitized(tmp_path, label, args, code):
    invalid = tmp_path / "invalid.json"
    invalid.write_bytes(document(role=""))
    fixed = tuple(
        str(ROOT / "specs" / "agent-definition" / "fixtures" / "bundle-v1.json") if part == "BUNDLE"
        else str(invalid) if part == "SENTINEL"
        else part
        for part in args
    )
    result = cli(*fixed)
    assert result.returncode == (4 if code == "IO_ERROR" else 2)
    assert result.stdout == b""
    assert json.loads(result.stderr) == {"error": code}
