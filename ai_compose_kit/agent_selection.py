"""Resolve an instance against the application's current eligible set."""

from dataclasses import dataclass
from typing import Literal

from ai_compose_kit.definition import validate_definition_id, validate_revision
from ai_compose_kit.errors import DefinitionError


@dataclass(frozen=True, slots=True)
class Candidate:
    instance_id: str
    display_name: str


@dataclass(frozen=True, slots=True)
class Instance(Candidate):
    definition_id: str
    revision: int


@dataclass(frozen=True, slots=True)
class Selection:
    status: Literal["query_failed", "no_match", "choose", "selected", "unavailable"]
    candidates: tuple[Candidate, ...] = ()
    selected: Instance | None = None


def select_agent(eligible: tuple[Instance, ...] | None, *, selected_id: str | None = None) -> Selection:
    """Pass None for a failed lookup and a fresh eligible snapshot before handoff."""
    if eligible is None:
        return Selection("query_failed")

    by_id: dict[str, Instance] = {}
    for instance in eligible:
        if not isinstance(instance.instance_id, str) or not instance.instance_id.strip():
            raise DefinitionError("INVALID_INPUT", "Invalid instance ID")
        if instance.instance_id in by_id:
            raise DefinitionError("INVALID_INPUT", "Duplicate instance ID")
        by_id[instance.instance_id] = Instance(
            instance.instance_id,
            instance.display_name,
            validate_definition_id(instance.definition_id),
            validate_revision(instance.revision),
        )

    candidates = tuple(Candidate(item.instance_id, item.display_name) for item in by_id.values())
    if selected_id is not None:
        selected = by_id.get(selected_id)
        if selected is None:
            return Selection("unavailable", candidates)
        return Selection("selected", candidates, selected)
    if not candidates:
        return Selection("no_match")
    if len(candidates) == 1:
        return Selection("selected", candidates, by_id[candidates[0].instance_id])
    return Selection("choose", candidates)
