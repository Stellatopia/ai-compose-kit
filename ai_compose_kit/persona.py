"""AI-F17 Persona authoring: pure rendering and application to a definition revision.

Rendering and application are deterministic functions over bytes. They reuse the
F16 strict JSON reader, bundle parser and canonical serializer instead of
duplicating them, and depend on no database, environment, model or network.
"""

from __future__ import annotations

import copy

from ai_compose_kit.definition import (
    _canonical_bytes,
    _is_strict_int,
    _parse_strict_json_object,
    parse_and_validate_bundle,
)
from ai_compose_kit.errors import DefinitionError

PERSONA_SCHEMA_VERSION = 1
# Required keys of the authoring document; interaction_guidance is optional.
PERSONA_KEYS_REQUIRED = frozenset({"schema_version", "role", "objectives"})
PERSONA_KEYS_OPTIONAL = frozenset({"interaction_guidance"})
# Upper bound of the rendered system text, in Unicode code points.
MAX_RENDERED_CODEPOINTS = 65536

_GUIDANCE = "interaction_guidance"


def _invalid(message: str) -> DefinitionError:
    return DefinitionError("INVALID_INPUT", message)


def _nonblank_items(value: object, field: str) -> list[str]:
    """Validate a non-empty or optional array of nonblank literal strings."""
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _invalid(f"{field} must be an array of strings")
    if any("\r" in item for item in value):
        raise _invalid("Carriage return is not permitted")
    if any(not item.strip() for item in value):
        raise _invalid(f"{field} items must not be blank")
    return list(value)


def _persona_document(data: bytes) -> tuple[str, list[str], list[str]]:
    """Decode and validate a Persona document; return role, objectives, guidance."""
    if not isinstance(data, bytes):
        raise _invalid("Input must be bytes")
    # A carriage return is refused, never normalized, wherever it appears.
    if b"\r" in data:
        raise _invalid("Carriage return is not permitted")
    root = _parse_strict_json_object(data)
    if any("\r" in key for key in root) or any(
        isinstance(value, str) and "\r" in value for value in root.values()
    ):
        raise _invalid("Carriage return is not permitted")
    keys = frozenset(root.keys())
    if not PERSONA_KEYS_REQUIRED.issubset(keys) or not keys.issubset(
        PERSONA_KEYS_REQUIRED | PERSONA_KEYS_OPTIONAL
    ):
        raise _invalid("Invalid Persona keys")

    role = root["role"]
    if not isinstance(role, str):
        raise _invalid("role must be a string")
    objectives = root["objectives"]
    if not isinstance(objectives, list):
        raise _invalid("objectives must be an array")
    guidance = root.get(_GUIDANCE, [])
    if not isinstance(guidance, list):
        raise _invalid(f"{_GUIDANCE} must be an array")

    # Shape and content errors take precedence over an unsupported version.
    if not role.strip():
        raise _invalid("role must not be blank")
    items = _nonblank_items(objectives, "objectives")
    if not items:
        raise _invalid("objectives must not be empty")
    checked_guidance = _nonblank_items(guidance, _GUIDANCE)

    version = root["schema_version"]
    if not _is_strict_int(version) or version < 1:
        raise _invalid("Invalid schema_version")
    if version != PERSONA_SCHEMA_VERSION:
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported Persona schema version")
    return role, items, checked_guidance


def render_persona(data: bytes) -> bytes:
    """Render a strict Persona authoring document to deterministic system text."""
    role, objectives, guidance = _persona_document(data)
    sections = ["Role:\n" + role, "Objectives:\n" + "\n".join(f"- {item}" for item in objectives)]
    if guidance:
        sections.append("Interaction Guidance:\n" + "\n".join(f"- {item}" for item in guidance))
    text = "\n\n".join(sections) + "\n"
    if not 1 <= len(text) <= MAX_RENDERED_CODEPOINTS:
        raise _invalid("Rendered text exceeds the code point bound")
    return text.encode("utf-8")


def apply_persona(bundle: bytes, persona: bytes, *, revision: int) -> bytes:
    """Apply rendered Persona text to an existing bundle as a new explicit revision."""
    envelope, _ = parse_and_validate_bundle(bundle)
    rendered = render_persona(persona)
    if not _is_strict_int(revision) or revision < 1 or revision <= envelope["revision"]:
        raise _invalid("Invalid revision")

    native = copy.deepcopy(envelope["native_config"])
    native["system"] = rendered.decode("utf-8")
    candidate = dict(envelope)
    candidate["revision"] = revision
    candidate["native_config"] = native
    # Canonical bytes enforce the bundle byte bound; the parser revalidates the
    # whole result, including the replaced system text.
    canonical = _canonical_bytes(candidate)
    return parse_and_validate_bundle(canonical)[1]
