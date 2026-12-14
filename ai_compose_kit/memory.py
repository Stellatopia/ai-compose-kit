"""AI-F32 Session Memory component contract: rejecting seam only.

No production behaviour. ``SessionMemory`` raises ``NotImplementedError`` from its
named seams so every behavioural oracle in the protected baseline fails with a
meaningful behaviour Red, never an import or fixture error.

Contract (see ``specs/context-memory/spec.md``): bounded, ephemeral, per-session
history scoped by a trusted (application, owner, session) tuple supplied by the caller.
Nothing is persisted across process restarts, no session is discovered or resumed, a
session is opened explicitly, expires at a fixed instant and cannot be refreshed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

NOT_IMPLEMENTED = "session memory is not implemented"

TURN_FIELDS = frozenset({"turn_id", "role", "text"})
Scope = tuple[str, str, str]  # (application, owner, session): a trusted caller-supplied tuple


class SessionMemory:
    """Rejecting seam for bounded session-local memory."""

    def __init__(
        self,
        max_turns: int,
        max_bytes: int,
        ttl_s: int,
        clock: Callable[[], float],
    ) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def open(self, scope: Scope) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def append(self, scope: Scope, turn: Mapping[str, Any]) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def list(self, scope: Scope) -> list[dict[str, Any]]:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def delete(self, scope: Scope, turn_id: str) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def close(self, scope: Scope) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)
