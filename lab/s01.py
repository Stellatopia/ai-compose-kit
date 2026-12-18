"""S01: trusted discovery of eligible tools, bound to an authenticated subject."""

import re
from http.client import HTTPException

from ai_compose_kit.composition import select_tools, validate_manifest
from ai_compose_kit.errors import DefinitionError


def _listed(page, kind):
    """Map tool id -> version for rows of the requested type that are current."""
    rows = {}
    if not isinstance(page, dict):
        return rows
    for item in page.get("items") or []:
        if not isinstance(item, dict) or item.get("type") != kind:
            continue
        tool_id, version = item.get("id"), item.get("version")
        if isinstance(tool_id, str) and tool_id and type(version) is int and version > 0:
            if tool_id in rows:
                return {}
            rows[tool_id] = version
    return rows


def discover(client, kind, manifest_bytes, skills):
    """Return [{"id", "version"}] rows in manifest order; any doubt yields []."""
    if not isinstance(skills, list) or not skills or not all(isinstance(s, str) for s in skills):
        return []
    try:
        manifest = validate_manifest(manifest_bytes)
        wanted = select_tools(manifest, list(skills))
        listed = _listed(client.list_tools(kind), kind)
    except (DefinitionError, ValueError, OSError, HTTPException, KeyError, TypeError):
        return []
    rows = []
    for tool_id in wanted:
        if tool_id not in listed:
            continue
        try:
            allowed = client.authorize(tool_id, listed[tool_id])
        except (DefinitionError, ValueError, OSError, HTTPException, KeyError, TypeError):
            return []
        if allowed is True:
            rows.append({"id": tool_id, "version": listed[tool_id]})
    return rows


CONTRACTS = {
    "tool.read": ("lookup", "query"),
    "inventory.lookup": ("inventory", "sku"),
    "ticket.lookup": ("ticket", "ticket_id"),
}


def selection(raw, candidates):
    """Decode model output as data only; permit one typed, discovered choice."""
    import json

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("ambiguous")
        return dict(pairs)

    try:
        d = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict) or set(d) != {"id", "version", "args"}:
        return None
    if (
        type(d["version"]) is not int
        or d["version"] < 1
        or not isinstance(d["id"], str)
        or d["id"] not in CONTRACTS
    ):
        return None
    if {"id": d["id"], "version": d["version"]} not in candidates:
        return None
    key = CONTRACTS[d["id"]][1]
    args = d["args"]
    if not isinstance(args, dict) or set(args) != {key}:
        return None
    text = args[key]
    if type(text) is not str or not text.strip() or len(text) > 32:
        return None
    return d


def single_input(expected, properties, required, closed):
    return closed is True and properties == [expected] and required == [expected]


def valid_abstention(literal, selected, executions, error):
    return literal == "null" and selected is False and executions == 0 and error is False


def closed_definition(names, schema):
    return set(names) == {"type", "description", "attributes", "input_schema", "id", "version"} and set(
        schema
    ) == {"type", "properties", "required", "additionalProperties"}


def bound_attributes(kind, keys):
    if kind == "inventory":
        return set(keys) == {"warehouse"}
    if kind == "ticket":
        return set(keys) == {"queue"}
    return False


def validate_tools(tools):
    seen = set()
    for item in tools:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise TypeError("malformed tool")
        name = item["id"]
        if name not in ("inventory.lookup", "ticket.lookup") or name in seen:
            raise ValueError("unsupported or ambiguous tool")
        seen.add(name)
        kind, key = CONTRACTS[name]
        schema = item.get("input_schema")
        attrs = item.get("attributes")
        if (
            type(schema) is not dict
            or not closed_definition(list(item), list(schema))
            or type(attrs) is not dict
            or not bound_attributes(kind, list(attrs))
            or not all(type(v) is str and re.fullmatch("[A-Z][0-9]{1,8}", v) for v in attrs.values())
            or not isinstance(item["description"], str)
            or not item["description"].strip()
            or not isinstance(schema["properties"], dict)
        ):
            raise ValueError("unexpected tool metadata")
        if (
            item["type"] != kind
            or type(item["version"]) is not int
            or item["version"] < 1
            or schema.get("type") != "object"
            or not single_input(
                key,
                list(schema.get("properties", {})),
                schema.get("required"),
                schema.get("additionalProperties") is False,
            )
            or schema["properties"][key] != {"type": "string"}
        ):
            raise ValueError("incompatible tool")
