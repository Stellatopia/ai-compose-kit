"""Gate expert creation on a fresh, application-owned decision."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from ai_compose_kit.definition import validate_definition_id, validate_revision
from ai_compose_kit.errors import DefinitionError


def _valid_text(value: object) -> bool:
    if type(value) is not str or not value.strip() or "\x00" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


@dataclass(frozen=True)
class Proposal:
    app: str
    request: str
    name: str
    version: int
    duties: str
    binding: str
    definition_id: str
    revision: int
    private_ref: str

    def __post_init__(self):
        for value in (self.app, self.request, self.name, self.duties, self.binding, self.private_ref):
            if not _valid_text(value):
                raise DefinitionError("INVALID_INPUT")
        validate_definition_id(self.definition_id)
        validate_revision(self.version)
        validate_revision(self.revision)


@dataclass(frozen=True)
class Approval:
    reviewer: str
    proposal: Proposal
    decision: Literal["create", "reuse"]
    reuse_id: str | None = None


@dataclass(frozen=True)
class Receipt:
    proposal: Proposal
    identity: str


class Lookup(Enum):
    ABSENT = "absent"
    UNKNOWN = "unknown"


def _confirmed(result: object, proposal: Proposal, expected: str | None = None) -> str | None:
    if (
        type(result) is not Receipt
        or type(result.proposal) is not Proposal
        or result.proposal != proposal
        or not _valid_text(result.identity)
    ):
        return None
    if expected is not None and result.identity != expected:
        return None
    return result.identity


def create_expert(
    current_app: str,
    proposal: Proposal,
    *,
    read_approval: Callable[[str, str], Approval | None],
    lookup: Callable[[str, str], Receipt | Lookup],
    submit: Callable[[Proposal], str | None],
) -> str | None:
    """Return a selected or confirmed identity, or None when confirmation is pending.

    The trusted host supplies the current proposal and callbacks. Only the atomic
    store may decide that a request is absent and eligible for first submission.
    """
    if type(proposal) is not Proposal or not _valid_text(current_app) or proposal.app != current_app:
        raise DefinitionError("UNAUTHORIZED")
    key = (current_app, proposal.request)
    approval = read_approval(*key)
    if (
        type(approval) is not Approval
        or type(approval.reviewer) is not str
        or approval.reviewer != "Kover"
        or type(approval.proposal) is not Proposal
        or approval.proposal != proposal
        or type(approval.decision) is not str
    ):
        raise DefinitionError("UNAUTHORIZED")
    if approval.decision == "reuse" and _valid_text(approval.reuse_id):
        return approval.reuse_id
    if approval.decision != "create" or approval.reuse_id is not None:
        raise DefinitionError("UNAUTHORIZED")

    try:
        existing = lookup(*key)
        if existing is not Lookup.ABSENT:
            return _confirmed(existing, proposal)
        try:
            expected = submit(proposal)
        except TimeoutError:
            expected = None
        result = lookup(*key)
    except TimeoutError:
        return None
    if expected is not None and not _valid_text(expected):
        return None
    return _confirmed(result, proposal, expected)
