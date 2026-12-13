"""Pure definition envelope, canonical serialization and native bundle conversion.

Usable without a database, CLI, environment variables or OpenCode installation.
"""

from __future__ import annotations

import json
import re

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.opencode import validate_native_agent

MAX_DOCUMENT_BYTES = 262144
MAX_NAME_CHARS = 128
MIN_REVISION = 1
MAX_REVISION = 2147483647

SUPPORTED_SCHEMA_VERSION = 1
SUPPORTED_HARNESS_ID = "opencode"
SUPPORTED_HARNESS_VERSION = "2.5.0"

ENVELOPE_KEYS = frozenset({"schema_version", "definition_id", "revision", "name", "harness", "native_config"})
HARNESS_KEYS = frozenset({"id", "version"})
DEFINITION_ID_RE = re.compile(r"\Aack-[a-z][a-z0-9-]{0,58}\Z", re.ASCII)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_scalar_string(value: str) -> str:
    if "\x00" in value:
        raise DefinitionError("INVALID_INPUT", "NUL character is not permitted")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise DefinitionError("INVALID_INPUT", "Invalid Unicode scalar sequence") from None
    return value


def _check_json_strings(root: object) -> None:
    stack: list[object] = [root]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            _check_scalar_string(value)
        elif isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                _check_scalar_string(key)
                stack.append(item)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise DefinitionError("INVALID_INPUT", "Duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(_token: str) -> object:
    raise DefinitionError("INVALID_INPUT", "Non-finite JSON number")


def _parse_strict_json_object(data: bytes) -> dict[str, object]:
    if not isinstance(data, bytes):
        raise DefinitionError("INVALID_INPUT", "Input must be bytes")
    if not (1 <= len(data) <= MAX_DOCUMENT_BYTES):
        raise DefinitionError("INVALID_INPUT", "Document size out of bounds")
    if data.startswith(b"\xef\xbb\xbf"):
        raise DefinitionError("INVALID_INPUT", "UTF-8 BOM is not permitted")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise DefinitionError("INVALID_INPUT", "Input is not valid UTF-8") from None
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except DefinitionError:
        raise
    except (ValueError, RecursionError):
        raise DefinitionError("INVALID_INPUT", "Input is not valid JSON") from None
    if not isinstance(parsed, dict):
        raise DefinitionError("INVALID_INPUT", "Root JSON value must be an object")
    _check_json_strings(parsed)
    return parsed


def _canonical_bytes(document: dict[str, object]) -> bytes:
    encoded = (
        json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        + b"\n"
    )
    if len(encoded) > MAX_DOCUMENT_BYTES:
        raise DefinitionError("INVALID_INPUT", "Canonical document exceeds size bound")
    return encoded


def validate_definition_id(value: object) -> str:
    if not isinstance(value, str):
        raise DefinitionError("INVALID_INPUT", "Invalid definition_id")
    _check_scalar_string(value)
    if not DEFINITION_ID_RE.fullmatch(value):
        raise DefinitionError("INVALID_INPUT", "Invalid definition_id format")
    return value


def validate_revision(value: object) -> int:
    if not _is_strict_int(value) or not (MIN_REVISION <= value <= MAX_REVISION):
        raise DefinitionError("INVALID_INPUT", "Invalid revision")
    return value


def validate_name(value: object) -> str:
    if not isinstance(value, str):
        raise DefinitionError("INVALID_INPUT", "Invalid name")
    _check_scalar_string(value)
    if not value or not value.strip() or len(value) > MAX_NAME_CHARS:
        raise DefinitionError("INVALID_INPUT", "Invalid name value or length")
    return value


def parse_and_validate_bundle(data: bytes) -> tuple[dict[str, object], bytes]:
    """Validate strict UTF-8 bundle bytes and return ``(validated_envelope, canonical_bytes)``."""
    root = _parse_strict_json_object(data)
    if frozenset(root.keys()) != ENVELOPE_KEYS:
        raise DefinitionError("INVALID_INPUT", "Invalid envelope keys")

    # Validate structural correctness before checking unsupported schema/harness versions.
    schema_version = root["schema_version"]
    if not _is_strict_int(schema_version) or schema_version < 1:
        raise DefinitionError("INVALID_INPUT", "Invalid schema_version")

    definition_id = validate_definition_id(root["definition_id"])
    revision = validate_revision(root["revision"])
    name = validate_name(root["name"])

    harness = root["harness"]
    if not isinstance(harness, dict) or frozenset(harness.keys()) != HARNESS_KEYS:
        raise DefinitionError("INVALID_INPUT", "Invalid harness object")
    harness_id = harness["id"]
    harness_version = harness["version"]
    if (
        not isinstance(harness_id, str)
        or not harness_id.strip()
        or not isinstance(harness_version, str)
        or not harness_version.strip()
    ):
        raise DefinitionError("INVALID_INPUT", "Invalid harness discriminator fields")

    native_config = root["native_config"]
    if not isinstance(native_config, dict):
        raise DefinitionError("INVALID_INPUT", "native_config must be a JSON object")

    if schema_version != SUPPORTED_SCHEMA_VERSION:
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported schema version")
    if harness_id != SUPPORTED_HARNESS_ID or harness_version != SUPPORTED_HARNESS_VERSION:
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported harness or version")

    validated_native = validate_native_agent(native_config)
    envelope: dict[str, object] = {
        "schema_version": SUPPORTED_SCHEMA_VERSION,
        "definition_id": definition_id,
        "revision": revision,
        "name": name,
        "harness": {"id": SUPPORTED_HARNESS_ID, "version": SUPPORTED_HARNESS_VERSION},
        "native_config": validated_native,
    }
    return envelope, _canonical_bytes(envelope)


def validate_bundle(data: bytes) -> bytes:
    """Validate a bundle document and return canonical UTF-8 JSON bytes ending with LF."""
    _, canonical = parse_and_validate_bundle(data)
    return canonical


def import_native(data: bytes, *, name: str, revision: int) -> bytes:
    """Validate a standalone single-agent OpenCode V2.5.0 document and wrap it as a canonical bundle."""
    validated_name = validate_name(name)
    validated_revision = validate_revision(revision)
    root = _parse_strict_json_object(data)
    if frozenset(root.keys()) != frozenset({"agents"}):
        raise DefinitionError("INVALID_INPUT", "Native document must contain only the agents key")
    agents = root["agents"]
    if not isinstance(agents, dict) or len(agents) != 1:
        raise DefinitionError("INVALID_INPUT", "Native document must define exactly one agent")

    ((raw_id, raw_native),) = agents.items()
    definition_id = validate_definition_id(raw_id)
    validated_native = validate_native_agent(raw_native)

    envelope: dict[str, object] = {
        "schema_version": SUPPORTED_SCHEMA_VERSION,
        "definition_id": definition_id,
        "revision": validated_revision,
        "name": validated_name,
        "harness": {"id": SUPPORTED_HARNESS_ID, "version": SUPPORTED_HARNESS_VERSION},
        "native_config": validated_native,
    }
    return _canonical_bytes(envelope)


def export_native(data: bytes) -> bytes:
    """Validate a bundle document and emit a canonical standalone OpenCode V2.5.0 native document."""
    envelope, _ = parse_and_validate_bundle(data)
    definition_id = envelope["definition_id"]
    native_config = envelope["native_config"]
    assert isinstance(definition_id, str)
    return _canonical_bytes({"agents": {definition_id: native_config}})
