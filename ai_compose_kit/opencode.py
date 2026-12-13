"""OpenCode V2.5.0 native profile validation only; no generic adapter interface."""

from __future__ import annotations

import re

from ai_compose_kit.errors import DefinitionError

REQUIRED_NATIVE_KEYS = frozenset({"description", "system", "mode", "permissions"})
ALLOWED_NATIVE_KEYS = REQUIRED_NATIVE_KEYS | frozenset({"model", "steps", "disabled", "hidden", "color"})
PERMISSION_KEYS = frozenset({"action", "resource", "effect"})
MODEL_OBJECT_KEYS = frozenset({"providerID", "model", "variant"})

ALLOWED_MODES = frozenset({"primary", "subagent", "all"})
ALLOWED_EFFECTS = frozenset({"allow", "deny", "ask"})

MAX_DESCRIPTION_CHARS = 1024
MAX_SYSTEM_CHARS = 65536
MAX_MODEL_REF_CHARS = 256
MIN_STEPS = 1
MAX_STEPS = 1000

MODEL_COMPONENT_RE = re.compile(r"\A[A-Za-z0-9._-]+\Z", re.ASCII)
MODEL_PATH_RE = re.compile(r"\A[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\Z", re.ASCII)
COLOR_RE = re.compile(r"\A#[0-9A-Fa-f]{6}\Z", re.ASCII)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_scalar_string(value: object) -> str:
    if not isinstance(value, str):
        raise DefinitionError("INVALID_INPUT", "Expected string value")
    if "\x00" in value:
        raise DefinitionError("INVALID_INPUT", "NUL character is not permitted")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise DefinitionError("INVALID_INPUT", "Invalid Unicode scalar sequence") from None
    return value


def _require_nonblank_text(value: object, *, max_chars: int) -> str:
    text = _require_scalar_string(value)
    if not text or not text.strip() or len(text) > max_chars:
        raise DefinitionError("INVALID_INPUT", "Invalid text value or length")
    return text


def _validate_model(value: object) -> str | dict[str, str]:
    if isinstance(value, str):
        text = _require_scalar_string(value)
        if not text or len(text) > MAX_MODEL_REF_CHARS:
            raise DefinitionError("INVALID_INPUT", "Invalid model reference")
        hash_count = text.count("#")
        if hash_count > 1:
            raise DefinitionError("INVALID_INPUT", "Invalid model variant separator")
        if hash_count == 1:
            base, variant = text.split("#", 1)
            if not MODEL_COMPONENT_RE.fullmatch(variant):
                raise DefinitionError("INVALID_INPUT", "Invalid model variant")
        else:
            base = text
        if "/" not in base:
            raise DefinitionError("INVALID_INPUT", "Invalid model provider separator")
        provider, model_path = base.split("/", 1)
        if not MODEL_COMPONENT_RE.fullmatch(provider) or not MODEL_PATH_RE.fullmatch(model_path):
            raise DefinitionError("INVALID_INPUT", "Invalid model reference syntax")
        return text

    if isinstance(value, dict):
        keys = frozenset(value.keys())
        if "providerID" not in keys or "model" not in keys or not keys.issubset(MODEL_OBJECT_KEYS):
            raise DefinitionError("INVALID_INPUT", "Invalid model object keys")
        provider = _require_scalar_string(value["providerID"])
        model_path = _require_scalar_string(value["model"])
        if not MODEL_COMPONENT_RE.fullmatch(provider) or not MODEL_PATH_RE.fullmatch(model_path):
            raise DefinitionError("INVALID_INPUT", "Invalid model object fields")
        validated: dict[str, str] = {"providerID": provider, "model": model_path}
        combined_len = len(provider) + 1 + len(model_path)
        if "variant" in value:
            variant = _require_scalar_string(value["variant"])
            if not MODEL_COMPONENT_RE.fullmatch(variant):
                raise DefinitionError("INVALID_INPUT", "Invalid model object variant")
            validated["variant"] = variant
            combined_len += 1 + len(variant)
        if combined_len > MAX_MODEL_REF_CHARS:
            raise DefinitionError("INVALID_INPUT", "Model reference exceeds length limit")
        return validated

    raise DefinitionError("INVALID_INPUT", "Invalid model value type")


def _validate_permissions(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise DefinitionError("INVALID_INPUT", "Permissions must be a list")
    validated: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict) or frozenset(item.keys()) != PERMISSION_KEYS:
            raise DefinitionError("INVALID_INPUT", "Invalid permission rule object")
        action = _require_scalar_string(item["action"])
        resource = _require_scalar_string(item["resource"])
        effect = _require_scalar_string(item["effect"])
        if not action or not resource or effect not in ALLOWED_EFFECTS:
            raise DefinitionError("INVALID_INPUT", "Invalid permission rule values")
        validated.append({"action": action, "resource": resource, "effect": effect})
    return validated


def validate_native_agent(obj: object) -> dict[str, object]:
    """Validate an OpenCode V2.5.0 native agent configuration object without rewriting values."""
    if not isinstance(obj, dict):
        raise DefinitionError("INVALID_INPUT", "Native configuration must be a JSON object")
    keys = frozenset(obj.keys())
    if not REQUIRED_NATIVE_KEYS.issubset(keys) or not keys.issubset(ALLOWED_NATIVE_KEYS):
        raise DefinitionError("INVALID_INPUT", "Invalid native configuration keys")

    description = _require_nonblank_text(obj["description"], max_chars=MAX_DESCRIPTION_CHARS)
    system = _require_nonblank_text(obj["system"], max_chars=MAX_SYSTEM_CHARS)
    mode = _require_scalar_string(obj["mode"])
    if mode not in ALLOWED_MODES:
        raise DefinitionError("INVALID_INPUT", "Invalid native agent mode")
    permissions = _validate_permissions(obj["permissions"])

    validated: dict[str, object] = {
        "description": description,
        "system": system,
        "mode": mode,
        "permissions": permissions,
    }

    if "model" in obj:
        validated["model"] = _validate_model(obj["model"])

    if "steps" in obj:
        steps = obj["steps"]
        if not _is_strict_int(steps) or not (MIN_STEPS <= steps <= MAX_STEPS):
            raise DefinitionError("INVALID_INPUT", "Invalid steps value")
        validated["steps"] = steps

    if "disabled" in obj:
        disabled = obj["disabled"]
        if not isinstance(disabled, bool):
            raise DefinitionError("INVALID_INPUT", "Invalid disabled flag")
        validated["disabled"] = disabled

    if "hidden" in obj:
        hidden = obj["hidden"]
        if not isinstance(hidden, bool):
            raise DefinitionError("INVALID_INPUT", "Invalid hidden flag")
        validated["hidden"] = hidden

    if "color" in obj:
        color = _require_scalar_string(obj["color"])
        if not COLOR_RE.fullmatch(color):
            raise DefinitionError("INVALID_INPUT", "Invalid color format")
        validated["color"] = color

    return validated
