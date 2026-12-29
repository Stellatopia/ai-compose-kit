"""Pure cross-app counting of distinct abstract needs reported by their hosts.

Inputs are pre-grouped abstract demand records supplied by a trusted caller.
This module does not read source material, identity records or storage, and it
does not call a model, nominate experts or create anything.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ai_compose_kit.errors import DefinitionError

MIN_DISTINCT_NEEDS = 10
RECORD_FIELDS = frozenset({"topic", "need_ref", "host", "submitter", "eligible"})


def _validated_identifier(raw: Mapping[str, object], field: str) -> str:
    value = raw[field]
    if not isinstance(value, str) or not value.strip():
        raise DefinitionError("INVALID_INPUT", "Invalid need record identifier")
    if "\x00" in value:
        raise DefinitionError("INVALID_INPUT", "Invalid need record identifier")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise DefinitionError("INVALID_INPUT", "Invalid need record identifier") from None
    return value


def _validated_record(raw: object) -> tuple[str, str, str, str, bool]:
    if not isinstance(raw, Mapping) or frozenset(raw.keys()) != RECORD_FIELDS:
        raise DefinitionError("INVALID_INPUT", "Invalid need record")
    topic = _validated_identifier(raw, "topic")
    need_ref = _validated_identifier(raw, "need_ref")
    host = _validated_identifier(raw, "host")
    submitter = _validated_identifier(raw, "submitter")
    eligible = raw["eligible"]
    if not isinstance(eligible, bool):
        raise DefinitionError("INVALID_INPUT", "Invalid need record scope")
    return topic, need_ref, host, submitter, eligible


def count_host_reported_needs(records: object) -> list[dict[str, object]]:
    """Return eligible topics with at least ten distinct host-reported needs.

    ``eligible`` is the trusted upstream scope. Missing or malformed scope
    rejects the input instead of counting every record. Entries whose submitter
    is not the host are rejected before counting or conflict checks. A single
    eligible (topic, need_ref) asserted with conflicting hosts rejects the whole
    input rather than guessing or returning a partial result.
    """
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes, bytearray)):
        raise DefinitionError("INVALID_INPUT", "Need records must be a sequence")

    hosts_by_need: dict[tuple[str, str], str] = {}
    for raw in records:
        topic, need_ref, host, submitter, eligible = _validated_record(raw)
        if not eligible or submitter != host:
            continue
        key = (topic, need_ref)
        existing = hosts_by_need.get(key)
        if existing is None:
            hosts_by_need[key] = host
        elif existing != host:
            raise DefinitionError("INVALID_INPUT", "Conflicting hosts for an eligible need")

    topic_counts: dict[str, int] = {}
    topic_hosts: dict[str, set[str]] = {}
    for (topic, _), host in hosts_by_need.items():
        topic_counts[topic] = topic_counts.get(topic, 0) + 1
        topic_hosts.setdefault(topic, set()).add(host)

    return [
        {
            "topic": topic,
            "distinct_count": count,
            "single_host": len(topic_hosts[topic]) == 1,
        }
        for topic, count in sorted(topic_counts.items())
        if count >= MIN_DISTINCT_NEEDS
    ]
