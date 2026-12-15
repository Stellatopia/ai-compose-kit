"""AI-F53 Evaluation: deterministic exact-match scoring with a fixed denominator.

Ground truth stays separate from the inference input, a case passes only by literal
equality, and failures, errors and runs that never happened all stay in the
denominator. Comparison is refused for anything but the same dataset content and
evaluator. See ``specs/evaluation/spec.md`` (V-01..V-05).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from .errors import DefinitionError

DATASET_FIELDS = frozenset({"dataset_id", "revision", "cases"})
CASE_FIELDS = frozenset({"case_id", "input", "expected"})
EVALUATOR_FIELDS = frozenset({"id", "revision"})
OUTCOME_FIELDS = frozenset({"case_id", "status", "output", "error"})
EVALUATORS = {"exact-match": 1}
CASE_STATUSES = ("PASS", "FAIL", "ERROR", "NOT_RUN")
SUMMARY_FIELDS = frozenset(
    {"pass_count", "fail_count", "error_count", "not_run_count", "total", "pass_rate", "coverage"}
)


def _nonblank_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _positive_int(value: object) -> bool:
    """A strict integer ``>= 1`` (``bool`` and floats are not revisions)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _validated_dataset(dataset: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(dataset, Mapping) or set(dataset) != DATASET_FIELDS:
        raise DefinitionError("INVALID_INPUT", "malformed dataset")
    if not _nonblank_str(dataset["dataset_id"]) or not _positive_int(dataset["revision"]):
        raise DefinitionError("INVALID_INPUT", "malformed dataset identity")
    cases = dataset["cases"]
    if not isinstance(cases, Sequence) or isinstance(cases, (str, bytes)) or not cases:
        raise DefinitionError("INVALID_INPUT", "dataset cases must be a non-empty list")
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, Mapping) or set(case) != CASE_FIELDS:
            raise DefinitionError("INVALID_INPUT", "malformed dataset case")
        if (
            not _nonblank_str(case["case_id"])
            or not isinstance(case["input"], str)
            or not isinstance(case["expected"], str)
        ):
            raise DefinitionError("INVALID_INPUT", "malformed dataset case")
        if case["case_id"] in seen:
            raise DefinitionError("INVALID_INPUT", "duplicate case id")
        seen.add(case["case_id"])
    return dict(dataset)


def _validated_evaluator(evaluator: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(evaluator, Mapping) or set(evaluator) != EVALUATOR_FIELDS:
        raise DefinitionError("INVALID_INPUT", "malformed evaluator")
    evaluator_id, revision = evaluator["id"], evaluator["revision"]
    if isinstance(evaluator_id, str) and evaluator_id.strip() and evaluator_id not in EVALUATORS:
        raise DefinitionError("UNSUPPORTED_POLICY", "no supported scorer for this evaluator")
    if evaluator_id not in EVALUATORS or not _positive_int(revision) or revision != EVALUATORS[evaluator_id]:
        raise DefinitionError("INVALID_INPUT", "unsupported evaluator revision")
    return dict(evaluator)


def _validated_outcomes(
    outcomes: Sequence[Mapping[str, Any]], cases: Sequence[Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    if not isinstance(outcomes, Sequence) or isinstance(outcomes, (str, bytes)):
        raise DefinitionError("INVALID_INPUT", "outcomes must be a list")
    known = {case["case_id"] for case in cases}
    by_case: dict[str, dict[str, Any]] = {}
    for outcome in outcomes:
        if not isinstance(outcome, Mapping) or set(outcome) != OUTCOME_FIELDS:
            raise DefinitionError("INVALID_INPUT", "malformed outcome")
        case_id, status, output, error = (outcome[key] for key in ("case_id", "status", "output", "error"))
        if case_id not in known or case_id in by_case:
            raise DefinitionError("INVALID_INPUT", "unknown or repeated outcome case")
        if status == "ok":
            well_formed = isinstance(output, str) and error is None
        elif status == "error":
            well_formed = output is None and _nonblank_str(error)
        else:
            well_formed = False
        if not well_formed:
            raise DefinitionError("INVALID_INPUT", "outcome does not match its status")
        by_case[case_id] = dict(outcome)
    return by_case


def _dataset_digest(dataset: Mapping[str, Any]) -> str:
    """SHA-256 of the dataset's canonical JSON without the trailing line feed."""
    canonical = json.dumps(dataset, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def prepare_inputs(dataset: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The inference-input projection in dataset order; ground truth never enters it."""
    validated = _validated_dataset(dataset)
    return [{"case_id": case["case_id"], "input": case["input"]} for case in validated["cases"]]


def evaluate(
    dataset: Mapping[str, Any],
    evaluator: Mapping[str, Any],
    outcomes: Sequence[Mapping[str, Any]],
    *,
    definition_digest: str,
) -> dict[str, Any]:
    """Per-case results and the fixed-denominator summary."""
    validated = _validated_dataset(dataset)
    scorer = _validated_evaluator(evaluator)
    if not isinstance(definition_digest, str):
        raise DefinitionError("INVALID_INPUT", "definition digest must be a string")
    cases = validated["cases"]
    by_case = _validated_outcomes(outcomes, cases)

    results: list[dict[str, Any]] = []
    for case in cases:
        outcome = by_case.get(case["case_id"])
        if outcome is None:
            status, reason = "NOT_RUN", "NOT_RUN"
        elif outcome["status"] == "error":
            status, reason = "ERROR", "OUTCOME_ERROR"
        elif outcome["output"] == case["expected"]:  # literal equality: no trim, no normalization
            status, reason = "PASS", None
        else:
            status, reason = "FAIL", "MISMATCH"
        results.append({"case_id": case["case_id"], "status": status, "reason": reason})

    total = len(cases)  # the only denominator: failures, errors and missing runs all stay in it
    counts = {status: sum(result["status"] == status for result in results) for status in CASE_STATUSES}
    not_run = counts["NOT_RUN"]
    summary = {
        **{f"{status.lower()}_count": counts[status] for status in CASE_STATUSES},
        "total": total,
        "pass_rate": counts["PASS"] / total,
        "coverage": (total - not_run) / total,
    }
    return {
        "dataset_id": validated["dataset_id"],
        "dataset_revision": validated["revision"],
        "dataset_digest": _dataset_digest(validated),
        "evaluator": scorer,
        "definition_digest": definition_digest,
        "cases": results,
        "summary": summary,
    }


def compare(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Comparison of two results of the same dataset content and evaluator."""
    same = ("dataset_id", "dataset_revision", "dataset_digest", "evaluator")
    if any(baseline.get(key) != candidate.get(key) for key in same):
        raise DefinitionError("INVALID_INPUT", "results are not comparable")
    if [case["case_id"] for case in baseline["cases"]] != [case["case_id"] for case in candidate["cases"]]:
        raise DefinitionError("INVALID_INPUT", "results are not comparable")
    baseline_rate, candidate_rate = baseline["summary"]["pass_rate"], candidate["summary"]["pass_rate"]
    return {
        "dataset_id": baseline["dataset_id"],
        "dataset_revision": baseline["dataset_revision"],
        "evaluator": baseline["evaluator"],
        "baseline_definition_digest": baseline["definition_digest"],
        "candidate_definition_digest": candidate["definition_digest"],
        "baseline_pass_rate": baseline_rate,
        "candidate_pass_rate": candidate_rate,
        "delta": candidate_rate - baseline_rate,
    }


def canonical_json(document: Mapping[str, Any]) -> str:
    """Canonical UTF-8 JSON: sorted keys, compact separators, one trailing line feed."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
