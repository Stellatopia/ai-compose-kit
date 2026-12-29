"""In-process shared consultation with a fixed host.

One discussion context. The trusted caller supplies member identities and the
set of objects approved for invitation in this session. Only joined members may
invite or post. Membership checks come from the caller context, never from
message text. No persistence, search, reporting or model calls.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_compose_kit.errors import DefinitionError


@dataclass(frozen=True)
class Turn:
    """One shared message with its actual speaker from the trusted context."""

    seq: int
    speaker: str
    text: str


def _require_identity(value: object, role: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DefinitionError("INVALID_INPUT", f"{role} identity must be a nonblank string")
    return value


class Consultation:
    """A single shared discussion. The host never changes."""

    def __init__(self, host: str, allowed_invitees: frozenset[str] | set[str]) -> None:
        self._host = _require_identity(host, "Host")
        self._allowed_invitees = frozenset(allowed_invitees)
        self._members: list[str] = [self._host]
        self._member_set: set[str] = {self._host}
        self._turns: list[Turn] = []

    @property
    def host(self) -> str:
        """The unchanged host, established at start from the caller context."""
        return self._host

    def members(self, actor: str) -> tuple[str, ...]:
        """Return members for a joined actor. Non-members cannot enumerate."""
        self._require_member(actor)
        return tuple(self._members)

    def invite(self, actor: str, guest: str) -> None:
        """Admit an approved guest on behalf of a joined member. Idempotent."""
        self._require_member(actor)
        guest_id = _require_identity(guest, "Guest")
        if guest_id in self._member_set:
            return
        if guest_id not in self._allowed_invitees:
            raise DefinitionError("UNAUTHORIZED", "Guest is not approved for this discussion")
        self._members.append(guest_id)
        self._member_set.add(guest_id)

    def post(self, actor: str, text: str) -> Turn:
        """Record a shared turn attributed to the trusted actor identity."""
        self._require_member(actor)
        if not isinstance(text, str) or not text.strip():
            raise DefinitionError("INVALID_INPUT", "Turn text must be a nonblank string")
        turn = Turn(seq=len(self._turns) + 1, speaker=actor, text=text)
        self._turns.append(turn)
        return turn

    def read(self, actor: str) -> tuple[Turn, ...]:
        """Return shared turns for a joined actor. Non-members cannot read."""
        self._require_member(actor)
        return tuple(self._turns)

    def _require_member(self, actor: object) -> None:
        actor_id = _require_identity(actor, "Actor")
        if actor_id not in self._member_set:
            raise DefinitionError("UNAUTHORIZED", "Actor is not a member of this discussion")
