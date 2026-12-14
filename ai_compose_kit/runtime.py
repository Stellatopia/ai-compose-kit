"""AI-F23 Runtime Foundation component contract: rejecting seam only.

No production runtime behavior. ``run`` raises ``NotImplementedError`` carrying the
named marker so every behavioral oracle in the protected baseline fails with a
meaningful behavior Red, never an import or fixture error. Native process execution,
isolation and provider integration are deliberately absent until applicable Design
Ready approval and explicit implementation allocation. ``execute`` and ``cancelled``
are the component-only internal process seam used by tests for fault injection.
"""

from __future__ import annotations

NOT_IMPLEMENTED = "runtime foundation is not implemented"


def run(
    bundle: bytes,
    request: dict[str, object],
    authority: dict[str, object] | None,
    *,
    execute=None,
    cancelled: bool | callable = False,
) -> dict[str, object]:
    """Rejecting seam for the synchronous one-shot Run contract."""
    raise NotImplementedError(NOT_IMPLEMENTED)
