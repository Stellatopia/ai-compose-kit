"""User constraint gate for the existing bounded inventory reader.

solve(x) takes ``[feedback, proposed_action, scope]`` where ``scope`` is
exactly ``{"region": "EU", "sku": "R77", "alternate": bool}``, the only user
constraint set the application supports. A permitted feedback/action pair
yields the reader arguments as a new object; anything else, or any malformed
input, yields ``None``. Region and sku come only from the fixed bindings, so
a proposed action can never override the user's scope.
"""

_REGION = "EU"
_SKU = "R77"
_ALTERNATE_SKU = "R88"

# (feedback, proposed_action) -> (sku, limit, cursor)
_BINDINGS = {
    ("fresh", "START"): (_SKU, 4, None),
    ("too_large", "SHRINK"): (_SKU, 2, None),
    ("more", "NEXT"): (_SKU, 2, "page_B"),
    ("empty", "ALTERNATE"): (_ALTERNATE_SKU, 4, None),
}


def _valid_scope(scope):
    """Return True when ``scope`` is exactly the supported constraint set."""
    return (
        isinstance(scope, dict)
        and set(scope) == {"region", "sku", "alternate"}
        and scope["region"] == _REGION
        and scope["sku"] == _SKU
        and isinstance(scope["alternate"], bool)
    )


def solve(x):
    """Return the reader arguments permitted for ``[feedback, proposed_action, scope]``.

    fresh+START, too_large+SHRINK and more+NEXT keep sku R77; empty+ALTERNATE
    selects R88 only when the user set ``alternate`` to exactly ``True``.
    Returns ``None`` for malformed input, any other scope, or any other pair.
    """
    if not isinstance(x, (list, tuple)) or len(x) != 3:
        return None
    feedback, proposed_action, scope = x
    if not _valid_scope(scope):
        return None
    if not isinstance(feedback, str) or not isinstance(proposed_action, str):
        return None
    binding = _BINDINGS.get((feedback, proposed_action))
    if binding is None:
        return None
    sku, limit, cursor = binding
    if proposed_action == "ALTERNATE" and scope["alternate"] is not True:
        return None
    return {"region": _REGION, "sku": sku, "limit": limit, "cursor": cursor}
