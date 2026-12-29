"""AI-F32 Session Memory: bounded, ephemeral, per-session history.

Every method takes a trusted ``(application, owner, session)`` tuple supplied by the
caller; that tuple is the only authority and is never derived from stored content. A
session is opened explicitly, expires at a fixed instant on the injected clock and is
not refreshed by activity. Nothing survives a restart; no session is discovered or
resumed. See ``specs/context-memory/spec.md`` (M-01..M-03).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .errors import DefinitionError

TURN_FIELDS = frozenset({"turn_id", "role", "text"})
Scope = tuple[str, str, str]  # (application, owner, session): a trusted caller-supplied tuple


def _nonnegative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _nonblank_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


class _Session:
    __slots__ = ("expires_at", "order", "turns", "used_bytes")

    def __init__(self, expires_at: float) -> None:
        self.expires_at = expires_at
        self.order: list[str] = []
        self.turns: dict[str, dict[str, Any]] = {}
        self.used_bytes = 0


class SessionMemory:
    """Bounded session-local memory scoped by a trusted ``(application, owner, session)`` tuple."""

    def __init__(
        self,
        max_turns: int,
        max_bytes: int,
        ttl_s: int,
        clock: Callable[[], float],
    ) -> None:
        if not all(_nonnegative_int(bound) for bound in (max_turns, max_bytes, ttl_s)):
            raise DefinitionError("INVALID_INPUT", "bounds and ttl must be nonnegative integers")
        if not callable(clock):
            raise DefinitionError("INVALID_INPUT", "clock must be callable")
        self._max_turns = max_turns
        self._max_bytes = max_bytes
        self._ttl_s = ttl_s
        self._clock = clock
        self._sessions: dict[Scope, _Session] = {}

    def _live(self, scope: Scope) -> _Session:
        """The open, unexpired session of exactly this scope; one refusal code for every other case."""
        session = self._sessions.get(scope)
        if session is None:
            raise DefinitionError("UNAUTHORIZED")
        if self._clock() >= session.expires_at:
            del self._sessions[scope]  # fixed expiry; the session is gone, not refreshed
            raise DefinitionError("UNAUTHORIZED")
        return session

    def _check_scope(self, scope: Scope) -> None:
        if not (isinstance(scope, tuple) and len(scope) == 3 and all(_nonblank_str(part) for part in scope)):
            raise DefinitionError("INVALID_INPUT", "scope must be (application, owner, session)")

    def open(self, scope: Scope) -> None:
        self._check_scope(scope)
        existing = self._sessions.get(scope)
        if existing is not None and self._clock() < existing.expires_at:
            raise DefinitionError("INVALID_INPUT", "session is already open")
        self._sessions[scope] = _Session(self._clock() + self._ttl_s)

    def append(self, scope: Scope, turn: Mapping[str, Any]) -> None:
        session = self._live(scope)
        if not isinstance(turn, Mapping) or set(turn) != TURN_FIELDS:
            raise DefinitionError("INVALID_INPUT", "malformed turn")
        if (
            not _nonblank_str(turn["turn_id"])
            or not isinstance(turn["role"], str)
            or not isinstance(turn["text"], str)
        ):
            raise DefinitionError("INVALID_INPUT", "malformed turn")
        turn_id = turn["turn_id"]
        if turn_id in session.turns:
            raise DefinitionError("INVALID_INPUT", "duplicate turn id")
        try:
            size = len(turn["text"].encode("utf-8"))
        except UnicodeEncodeError:
            raise DefinitionError("INVALID_INPUT", "turn text is not UTF-8 text") from None
        if len(session.turns) >= self._max_turns or session.used_bytes + size > self._max_bytes:
            raise DefinitionError("INVALID_INPUT", "session bound reached")
        session.turns[turn_id] = dict(turn)
        session.order.append(turn_id)
        session.used_bytes += size

    def list(self, scope: Scope) -> list[dict[str, Any]]:
        session = self._live(scope)
        return [dict(session.turns[turn_id]) for turn_id in session.order]

    def delete(self, scope: Scope, turn_id: str) -> None:
        session = self._live(scope)
        if turn_id not in session.turns:
            raise DefinitionError("INVALID_INPUT", "unknown turn id")
        session.used_bytes -= len(session.turns.pop(turn_id)["text"].encode("utf-8"))
        session.order.remove(turn_id)

    def close(self, scope: Scope) -> None:
        self._live(scope)
        del self._sessions[scope]
