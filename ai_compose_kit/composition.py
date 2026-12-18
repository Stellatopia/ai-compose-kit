"""AI-F19 skill and tool composition manifest: validation and deterministic selection.

Reserve item A01. Pure functions over bytes: a manifest declares tools and
skills, every skill names the tools it requires, and a selection resolves the
requested skills to the exact ordered set of tools they need. Validation refuses
duplicate identifiers, references to undeclared tools or skills and dependency
cycles. Nothing is executed, loaded or interpolated; no shared CLI is changed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ai_compose_kit.definition import _is_strict_int, _parse_strict_json_object
from ai_compose_kit.errors import DefinitionError

COMPOSITION_SCHEMA_VERSION = 1
MANIFEST_KEYS = frozenset({"schema_version", "tools", "skills"})
TOOL_KEYS = frozenset({"id", "name"})
SKILL_KEYS = frozenset({"id", "requires", "uses"})
# Canonical identifiers: a lowercase namespaced key such as ``tool.read``.
MAX_MANIFEST_BYTES = 262144
MAX_ITEMS = 256


def _invalid(message: str) -> DefinitionError:
    return DefinitionError("INVALID_INPUT", message)


def _valid_id(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 64:
        return False
    parts = value.split(".")
    if len(parts) < 2:  # namespace.name
        return False
    for part in parts:
        if (
            not part
            or not part[0].islower()
            or not part.isascii()
            or not part.replace("_", "").replace("-", "").isalnum()
        ):
            return False
    return True


def _valid_id_list(value: object) -> bool:
    return isinstance(value, list) and all(_valid_id(item) for item in value)


def validate_manifest(raw: bytes) -> dict[str, Any]:
    """Validate a composition manifest and return a frozen deep copy of it.

    Rules: one object with exactly ``schema_version`` (integer 1), ``tools``
    (non-empty array of ``{id, name}``) and ``skills`` (array of
    ``{id, requires, uses}``); identifiers are unique across each array and
    canonical; every ``requires`` names a declared tool; every ``uses`` names
    another declared skill; the skill graph has no cycle. Unknown or duplicate
    keys are refused by the strict JSON reader.
    """
    if not isinstance(raw, bytes):
        raise _invalid("Input must be bytes")
    if not 1 <= len(raw) <= MAX_MANIFEST_BYTES:
        raise _invalid("Manifest size out of bounds")
    root = _parse_strict_json_object(raw)
    if frozenset(root.keys()) != MANIFEST_KEYS:
        raise _invalid("Invalid manifest keys")
    version = root["schema_version"]
    if not _is_strict_int(version) or version < 1:
        raise _invalid("Invalid schema_version")
    if version != COMPOSITION_SCHEMA_VERSION:
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported composition schema version")

    tools = root["tools"]
    if not isinstance(tools, list) or not tools or len(tools) > MAX_ITEMS:
        raise _invalid("tools must be a non-empty array")
    tool_ids: list[str] = []
    for tool in tools:
        if not isinstance(tool, Mapping) or frozenset(tool.keys()) != TOOL_KEYS:
            raise _invalid("Invalid tool keys")
        tool_id, name = tool["id"], tool["name"]
        if not _valid_id(tool_id) or not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise _invalid("Invalid tool")
        tool_ids.append(tool_id)
    if len(set(tool_ids)) != len(tool_ids):
        raise _invalid("Duplicate tool id")

    skills = root["skills"]
    if not isinstance(skills, list) or len(skills) > MAX_ITEMS:
        raise _invalid("skills must be an array")
    skill_ids: list[str] = []
    for skill in skills:
        if not isinstance(skill, Mapping) or frozenset(skill.keys()) != SKILL_KEYS:
            raise _invalid("Invalid skill keys")
        skill_id, requires, uses = skill["id"], skill["requires"], skill["uses"]
        if not _valid_id(skill_id) or not _valid_id_list(requires) or not _valid_id_list(uses):
            raise _invalid("Invalid skill")
        if len(set(requires)) != len(requires) or len(set(uses)) != len(uses):
            raise _invalid("Duplicate entry in a skill")
        skill_ids.append(skill_id)
    if len(set(skill_ids)) != len(skill_ids):
        raise _invalid("Duplicate skill id")

    declared_tools, declared_skills = set(tool_ids), set(skill_ids)
    for skill in skills:
        for tool_id in skill["requires"]:
            if tool_id not in declared_tools:
                raise _invalid("Skill requires an undeclared tool")
        for other in skill["uses"]:
            if other not in declared_skills:
                raise _invalid("Skill uses an undeclared skill")
            if other == skill["id"]:
                raise _invalid("Skill uses itself")
    _reject_cycles(skills)

    return {
        "schema_version": COMPOSITION_SCHEMA_VERSION,
        "tools": [{"id": t["id"], "name": t["name"]} for t in tools],
        "skills": [{"id": s["id"], "requires": list(s["requires"]), "uses": list(s["uses"])} for s in skills],
    }


def _reject_cycles(skills: list[Any]) -> None:
    graph = {s["id"]: list(s["uses"]) for s in skills}
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        mark = state.get(node, 0)
        if mark == 1:
            raise _invalid("Skill dependency cycle")
        if mark == 2:
            return
        state[node] = 1
        for child in graph[node]:
            visit(child)
        state[node] = 2

    for node in graph:
        visit(node)


def select_tools(manifest: Mapping[str, Any], requested: list[str]) -> list[str]:
    """Resolve requested skills to the tools they need, directly or through used skills.

    The result is deterministic: declaration order of the manifest, no duplicates,
    independent of the order of ``requested``. Unknown skills and cycles are refused.
    """
    if not isinstance(requested, list) or not all(isinstance(item, str) for item in requested):
        raise _invalid("requested must be a list of skill ids")
    skills = {skill["id"]: skill for skill in manifest["skills"]}
    for skill_id in requested:
        if skill_id not in skills:
            raise _invalid("Unknown skill requested")
    needed: set[str] = set()
    pending = list(requested)
    while pending:
        skill_id = pending.pop()
        if skill_id in needed:
            continue
        needed.add(skill_id)
        pending.extend(skills[skill_id]["uses"])
    required: set[str] = set()
    for skill_id in needed:
        required.update(skills[skill_id]["requires"])
    return [tool["id"] for tool in manifest["tools"] if tool["id"] in required]
