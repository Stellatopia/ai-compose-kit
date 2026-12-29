"""Gate expert creation on a fresh, application-owned decision."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal
from uuid import UUID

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
    task: str | None = None

    def __post_init__(self):
        for value in (self.app, self.request, self.name, self.duties, self.binding, self.private_ref):
            if not _valid_text(value):
                raise DefinitionError("INVALID_INPUT")
        if self.task is not None and not _valid_text(self.task):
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


@dataclass(frozen=True)
class ApprovedRequest:
    """Fixed input matching the identity contract pending integration."""

    application: str
    request_ref: str
    candidate_version: str
    definition_id: str
    revision: int
    private_ref: str


@dataclass(frozen=True)
class Binding:
    instance_id: UUID
    request: ApprovedRequest


def _approved(approval: Approval | None, proposal: Proposal) -> Approval:
    if (
        type(approval) is not Approval
        or type(approval.reviewer) is not str
        or approval.reviewer != "Kover"
        or type(approval.proposal) is not Proposal
        or approval.proposal != proposal
        or type(approval.decision) is not str
    ):
        raise DefinitionError("UNAUTHORIZED")
    return approval


def _confirm_binding(result: object, request: ApprovedRequest, expected: object = None) -> str | None:
    if (
        type(result) is not Binding
        or type(result.instance_id) is not UUID
        or type(result.request) is not ApprovedRequest
        or type(result.request.revision) is not int
        or result.request != request
        or (expected is not None and expected != result)
    ):
        return None
    return str(result.instance_id)


def _bind_once(approval, read_approval, lookup, submit, claim_first):
    snapshot = approval.proposal
    key = (snapshot.app, snapshot.request)
    request = ApprovedRequest(
        *key, str(snapshot.version), snapshot.definition_id, snapshot.revision, snapshot.private_ref
    )
    existing = lookup(*key)
    if existing is not Lookup.ABSENT:
        return _confirm_binding(existing, request)
    if claim_first(*key) is not True:
        return None
    if _approved(read_approval(*key), snapshot) != approval:
        raise DefinitionError("UNAUTHORIZED")
    try:
        expected = submit(request)
    except TimeoutError:
        expected = None
    except DefinitionError as error:
        if error.code != "STORAGE_ERROR":
            raise
        expected = None
    result = lookup(*key)
    if _confirm_binding(expected, request) is None:
        return None
    return _confirm_binding(result, request, expected)


def create_expert(
    current_app: str,
    proposal: Proposal,
    *,
    read_approval: Callable[[str, str], Approval | None],
    lookup: Callable[[str, str], Receipt | Binding | Lookup],
    submit: Callable[[Proposal], str | None] | Callable[[ApprovedRequest], Binding],
    claim_first: Callable[[str, str], bool] | None = None,
) -> str | None:
    """Return a selected or confirmed identity, or None when confirmation is pending.

    Task proposals require claim_first. The host must atomically consume durable
    first-submission eligibility for the original application and request.
    Legacy callers supply receipts and own their submission gate.
    """
    if type(proposal) is not Proposal or not _valid_text(current_app) or proposal.app != current_app:
        raise DefinitionError("UNAUTHORIZED")
    key = (current_app, proposal.request)
    if (proposal.task is None) != (claim_first is None):
        raise DefinitionError("UNAUTHORIZED")
    try:
        approval = _approved(read_approval(*key), proposal)
    except TimeoutError:
        return None
    except DefinitionError as error:
        if error.code != "STORAGE_ERROR":
            raise
        return None
    if approval.decision == "reuse" and _valid_text(approval.reuse_id):
        return approval.reuse_id
    if approval.decision != "create" or approval.reuse_id is not None:
        raise DefinitionError("UNAUTHORIZED")

    if claim_first is not None:
        try:
            return _bind_once(approval, read_approval, lookup, submit, claim_first)
        except TimeoutError:
            return None
        except DefinitionError as error:
            if error.code != "STORAGE_ERROR":
                raise
            return None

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
