"""S01: trusted discovery of eligible tools, bound to an authenticated subject."""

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
