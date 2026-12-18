"""Reserve item A01: composition manifest validation and deterministic selection.

Literal oracle: specs/composition/fixtures/composition-v1.json. Expectations are
written by hand; nothing is derived from a second validator.
"""

import copy
import json
from pathlib import Path

import pytest

from ai_compose_kit.composition import select_tools, validate_manifest
from ai_compose_kit.errors import DefinitionError

FIXTURE = Path(__file__).resolve().parents[1] / "specs" / "composition" / "fixtures"
DOCUMENT = json.loads((FIXTURE / "composition-v1.json").read_text(encoding="utf-8"))


def encode(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def at_pointer(document, pointer):
    """Resolve a JSON pointer like /skills/0/requires to its parent container and key."""
    *parents, last = [part for part in pointer.split("/") if part]
    node = document
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    key = int(last) if isinstance(node, list) else last
    return node, key


def test_valid_manifest_is_frozen_copy():
    raw = encode(DOCUMENT["manifest"])
    validated = validate_manifest(raw)
    assert validated == DOCUMENT["manifest"]
    source = DOCUMENT["manifest"]
    validated["tools"].append({"id": "tool.extra", "name": "x"})
    validated["skills"][0]["requires"].append("tool.write")
    assert source["tools"][-1]["id"] == "tool.search"
    assert source["skills"][0]["requires"] == ["tool.read"]


@pytest.mark.parametrize("case", DOCUMENT["selections"], ids=lambda case: ",".join(case["requested"]))
def test_selection_is_deterministic_and_declaration_ordered(case):
    manifest = validate_manifest(encode(DOCUMENT["manifest"]))
    assert select_tools(manifest, case["requested"]) == case["tools"]


def test_selection_refuses_unknown_skill_and_bad_requests():
    manifest = validate_manifest(encode(DOCUMENT["manifest"]))
    for bad in (["skill.ghost"], [3], "skill.report", None):
        with pytest.raises(DefinitionError) as raised:
            select_tools(manifest, bad)  # type: ignore[arg-type]
        assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("case", DOCUMENT["invalid"], ids=lambda case: case["name"])
def test_invalid_manifests_are_refused(case):
    document = copy.deepcopy(DOCUMENT["manifest"])
    if case["name"] == "bad-version":
        document["schema_version"] = case["value"]
    elif case["name"] == "extra-root-key":
        document["selection"] = case["value"]
    elif case["name"] == "empty-tools":
        document["tools"] = case["value"]
    elif case["name"] == "duplicate-tool":
        document["tools"][1]["id"] = case["value"]
    elif case["name"] == "duplicate-skill":
        document["skills"][1]["id"] = case["value"]
    elif case["name"] == "missing-tool":
        document["skills"][0]["requires"] = [case["value"]]
    elif case["name"] == "undeclared-use" or case["name"] == "self-use":
        document["skills"][1]["uses"] = [case["value"]]
    elif case["name"] == "bad-tool-id":
        document["tools"][0]["id"] = case["value"]
    elif case["name"] == "duplicate-requires":
        document["skills"][0]["requires"] = case["value"]
    node, key = at_pointer(document, case["pointer"])
    assert node[key] == case["value"]
    with pytest.raises(DefinitionError):
        validate_manifest(encode(document))
    if case["name"] == "bad-version":
        with pytest.raises(DefinitionError) as raised:
            validate_manifest(encode(document))
        assert raised.value.code == "UNSUPPORTED_VERSION"


def test_dependency_cycle_is_refused():
    document = copy.deepcopy(DOCUMENT["manifest"])
    document["skills"].append({"id": "skill.loop", "requires": [], "uses": ["skill.report"]})
    document["skills"][1]["uses"] = ["skill.loop", "skill.summarize"]
    with pytest.raises(DefinitionError):
        validate_manifest(encode(document))


def test_document_level_refusals():
    for raw in (b"", b"[]", b"null", b"\xef\xbb\xbf" + encode(DOCUMENT["manifest"])):
        with pytest.raises(DefinitionError):
            validate_manifest(raw)
    duplicate_key = b'{"schema_version":1,"schema_version":1,"tools":[],"skills":[]}'
    with pytest.raises(DefinitionError):
        validate_manifest(duplicate_key)
    with pytest.raises(DefinitionError):
        validate_manifest("not bytes")  # type: ignore[arg-type]
    # The document bound is enforced on the raw bytes before decoding.
    padded = b" " * 262144 + encode(DOCUMENT["manifest"])
    with pytest.raises(DefinitionError):
        validate_manifest(padded)
