"""Review a trusted abstract topic against current coverage and display permissions."""

from collections.abc import Mapping, Sequence
from typing import Literal

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_opportunities import (
    _validated_identifier,
    _validated_record,
    count_host_reported_needs,
)

Coverage = Literal["full", "joint", "none", "unknown"]
Source = tuple[str, str, str]


def _task_refs(topic: str, tasks: Sequence[Mapping[str, object]]) -> set[str]:
    refs = set()
    for task in tasks:
        if not isinstance(task, Mapping) or task.keys() != {"topic", "need_ref", "eligible"}:
            raise DefinitionError("INVALID_INPUT", "Invalid direct task")
        task_topic = _validated_identifier(task, "topic")
        ref = _validated_identifier(task, "need_ref")
        if not isinstance(task["eligible"], bool):
            raise DefinitionError("INVALID_INPUT", "Invalid direct task scope")
        if task["eligible"] and task_topic == topic:
            refs.add(ref)
    return refs


def _recommend(catalog: Mapping[str, Coverage] | None) -> tuple[str, tuple[str, ...]]:
    if catalog is None:
        return "pending", ()
    for coverage, action in (("full", "reuse"), ("joint", "collaborate")):
        experts = tuple(sorted(expert for expert, value in catalog.items() if value == coverage))
        if experts:
            return action, experts
    if any(value != "none" for value in catalog.values()):
        return "pending", ()
    return "gap", ()


def review_need(
    topic: str,
    proposed_name: str,
    catalog: Mapping[str, Coverage] | None,
    tasks: Sequence[Mapping[str, object]],
    reports: Sequence[Mapping[str, object]],
    allowed_sources: Mapping[str, Source],
) -> dict[str, object]:
    """Return one review for a topic. Source grants apply only to this topic and request."""
    refs = _task_refs(topic, tasks)
    # Preserve EO-02 conflict rejection. Its aggregate alone cannot identify overlaps.
    count_host_reported_needs(reports)
    for report in reports:
        reported_topic, ref, host, submitter, eligible = _validated_record(report)
        if eligible and host == submitter and reported_topic == topic:
            refs.add(ref)

    action, experts = _recommend(catalog)
    return {
        "topic": topic,
        "distinct_count": len(refs),
        "action": action,
        "candidate": proposed_name if action == "gap" and refs else None,
        "experts": experts,
        "sources": tuple(allowed_sources[ref] for ref in sorted(refs) if ref in allowed_sources),
    }
