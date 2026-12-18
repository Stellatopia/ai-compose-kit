"""Structural validation of the capability veto input (AI #78).

solve(x) takes exactly ``{question, choice}``. ``question`` is a nonblank
string. ``choice`` is ``None``, a true abstain, or exactly
``{id, version, args}`` with a positive int ``version`` (never a bool or a
float), an ``id`` of inventory.lookup with args exactly ``{sku: ID}`` or
ticket.lookup with args exactly ``{ticket_id: ID}``, the ID being a nonblank
string other than the fabricated ``"null"``. Returns ``(question, tool)`` with
``tool`` None for an abstain, or ``None`` for any invalid input. The ID is
kept literally and never echoed. Pure: no imports, no I/O, no mutation.
"""

_KEYS = frozenset({"question", "choice"})
_CHOICE_KEYS = frozenset({"id", "version", "args"})
_ID_KEY = {"inventory.lookup": "sku", "ticket.lookup": "ticket_id"}
_FABRICATED = "null"


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_id(value):
    """Return True when ``value`` is a nonblank string that is not the fake ``null``."""
    return isinstance(value, str) and bool(value.strip()) and value != _FABRICATED


def solve(x):
    """Return ``(question, tool_or_None)``, or ``None`` when ``x`` is invalid."""
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    question, choice = x["question"], x["choice"]
    if not isinstance(question, str) or not question.strip():
        return None
    if choice is None:
        return question, None
    if not isinstance(choice, dict) or set(choice) != _CHOICE_KEYS:
        return None
    tool, version, args = choice["id"], choice["version"], choice["args"]
    if not isinstance(tool, str) or tool not in _ID_KEY:
        return None
    if not _is_int(version) or version < 1:
        return None
    key = _ID_KEY[tool]
    if not isinstance(args, dict) or set(args) != {key}:
        return None
    if not _is_id(args[key]):
        return None
    return question, tool
