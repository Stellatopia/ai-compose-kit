"""AI-F54 versioned evaluation dataset manifests: validation and split integrity.

Reserve item A06. A manifest wraps a dataset in the AI-F53 shape
(``dataset_id``, ``revision``, ``cases`` of ``{case_id, input, expected}``) with
named splits and a content digest. Validation proves that every case is in
exactly one split, that identifiers are unique, that the recorded digest equals
the digest of the canonical cases, and that one version succeeds another only
when the identifier is stable and the revision increases. It never evaluates
anything and never hands ground truth to an inference input; domain semantics
of the data stay with the dataset owner. Pure functions; no I/O.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from ai_compose_kit.definition import _parse_strict_json_object
from ai_compose_kit.errors import DefinitionError

DATASET_FIELDS = frozenset({"dataset_id", "revision", "cases"})
CASE_FIELDS = frozenset({"case_id", "input", "expected"})
MANIFEST_FIELDS = frozenset({"schema_version", "dataset", "splits", "digest"})
DIGEST_FIELDS = frozenset({"algorithm", "cases_sha256"})
MANIFEST_SCHEMA_VERSION = 1
SPLIT_NAME = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-_")
MAX_CASES = 100000


def _invalid(message: str) -> DefinitionError:
    return DefinitionError("INVALID_INPUT", message)


def canonical_json(document: Any) -> str:
    """Deterministic JSON: sorted keys, compact separators, no ASCII escaping, LF-terminated."""
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def cases_digest(cases: list[Mapping[str, Any]]) -> str:
    """SHA-256 over the canonical JSON of the cases in their recorded order."""
    return hashlib.sha256(canonical_json(cases).encode("utf-8")).hexdigest()


def _valid_case_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 128
        and all(ch.isascii() and (ch.isalnum() or ch in "._-") for ch in value)
    )


def validate_manifest(raw: bytes) -> dict[str, Any]:
    """Validate a manifest document and return a frozen deep copy.

    Rules: exact keys; ``schema_version`` integer 1 (another version is
    ``UNSUPPORTED_VERSION``); dataset in the AI-F53 shape with unique case ids;
    ``splits`` a non-empty object of named case-id lists where every case is in
    exactly one split; ``digest`` names ``sha256`` and equals the digest of the
    canonical cases. Duplicate keys and non-finite numbers are refused by the
    strict reader.
    """
    if not isinstance(raw, bytes):
        raise _invalid("Input must be bytes")
    root = _parse_strict_json_object(raw)
    if frozenset(root.keys()) != MANIFEST_FIELDS:
        raise _invalid("Invalid manifest keys")
    version = root["schema_version"]
    if type(version) is not int or version < 1:
        raise _invalid("Invalid schema_version")
    if version != MANIFEST_SCHEMA_VERSION:
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported manifest schema version")

    dataset = root["dataset"]
    if not isinstance(dataset, Mapping) or frozenset(dataset.keys()) != DATASET_FIELDS:
        raise _invalid("Invalid dataset keys")
    dataset_id, revision = dataset["dataset_id"], dataset["revision"]
    if not _valid_case_id(dataset_id):
        raise _invalid("Invalid dataset_id")
    if type(revision) is not int or revision < 1:
        raise _invalid("Invalid dataset revision")
    cases = dataset["cases"]
    if not isinstance(cases, list) or not cases or len(cases) > MAX_CASES:
        raise _invalid("cases must be a non-empty array")
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, Mapping) or frozenset(case.keys()) != CASE_FIELDS:
            raise _invalid("Invalid case keys")
        case_id = case["case_id"]
        if not _valid_case_id(case_id) or case_id in seen:
            raise _invalid("Invalid or duplicate case_id")
        if not isinstance(case["input"], str) or not isinstance(case["expected"], str):
            raise _invalid("case input and expected must be strings")
        seen.add(case_id)

    splits = root["splits"]
    if not isinstance(splits, Mapping) or not splits:
        raise _invalid("splits must be a non-empty object")
    assigned: set[str] = set()
    for name, members in splits.items():
        if not isinstance(name, str) or not name or len(name) > 64 or not set(name) <= SPLIT_NAME:
            raise _invalid("Invalid split name")
        if not isinstance(members, list):
            raise _invalid("a split must be an array of case ids")
        for case_id in members:
            if not isinstance(case_id, str) or case_id not in seen:
                raise _invalid("a split names an unknown case")
            if case_id in assigned:
                raise _invalid("a case is in more than one split")
            assigned.add(case_id)
    if assigned != seen:
        raise _invalid("every case must be in exactly one split")

    digest = root["digest"]
    if not isinstance(digest, Mapping) or frozenset(digest.keys()) != DIGEST_FIELDS:
        raise _invalid("Invalid digest keys")
    if digest["algorithm"] != "sha256":
        raise DefinitionError("UNSUPPORTED_VERSION", "Unsupported digest algorithm")
    recorded = digest["cases_sha256"]
    if (
        not isinstance(recorded, str)
        or len(recorded) != 64
        or any(ch not in "0123456789abcdef" for ch in recorded)
    ):
        raise _invalid("cases_sha256 must be a lowercase hex SHA-256")
    actual = cases_digest(cases)
    if recorded != actual:
        raise _invalid("digest does not match the cases")

    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "dataset": {
            "dataset_id": dataset_id,
            "revision": revision,
            "cases": [dict(case) for case in cases],
        },
        "splits": {name: list(members) for name, members in splits.items()},
        "digest": {"algorithm": "sha256", "cases_sha256": actual},
    }


def inference_view(manifest: Mapping[str, Any], split: str) -> list[dict[str, str]]:
    """The inference projection of one split: case ids and inputs, never ground truth."""
    if split not in manifest["splits"]:
        raise _invalid("Unknown split")
    inputs = {case["case_id"]: case["input"] for case in manifest["dataset"]["cases"]}
    return [{"case_id": case_id, "input": inputs[case_id]} for case_id in manifest["splits"][split]]


def check_succession(previous: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Compare a candidate manifest with the previous version of the same dataset.

    Requires the same ``dataset_id`` and a strictly greater revision. Reports
    whether the cases are byte-identical (same digest), which splits changed,
    and the cases added or removed. Refuses an unchanged revision.
    """
    if previous["dataset"]["dataset_id"] != candidate["dataset"]["dataset_id"]:
        raise _invalid("dataset_id changed between versions")
    before, after = previous["dataset"]["revision"], candidate["dataset"]["revision"]
    if type(after) is not int or after <= before:
        raise _invalid("candidate revision must be greater than the previous revision")
    before_ids = {case["case_id"] for case in previous["dataset"]["cases"]}
    after_ids = {case["case_id"] for case in candidate["dataset"]["cases"]}
    return {
        "dataset_id": candidate["dataset"]["dataset_id"],
        "from_revision": before,
        "to_revision": after,
        "cases_identical": previous["digest"]["cases_sha256"] == candidate["digest"]["cases_sha256"],
        "added": sorted(after_ids - before_ids),
        "removed": sorted(before_ids - after_ids),
        "changed_splits": sorted(
            name
            for name in set(previous["splits"]) | set(candidate["splits"])
            if previous["splits"].get(name) != candidate["splits"].get(name)
        ),
    }
