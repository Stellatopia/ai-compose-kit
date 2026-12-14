"""AI-F53 Evaluation component contract: rejecting seam only.

No production behaviour. Every function raises ``NotImplementedError`` carrying the
named marker so every behavioural oracle in the protected baseline fails with a
meaningful behaviour Red, never an import or fixture error.

Contract (see ``specs/evaluation/spec.md``): a versioned dataset with separate ground
truth, a versioned deterministic evaluator applied to externally supplied outcomes,
per-case PASS/FAIL/ERROR/NOT_RUN with a fixed denominator, and comparison of two
results of the same dataset and evaluator. No model is called and ground truth never
enters an inference input.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

NOT_IMPLEMENTED = "evaluation is not implemented"

DATASET_FIELDS = frozenset({"dataset_id", "revision", "cases"})
CASE_FIELDS = frozenset({"case_id", "input", "expected"})
EVALUATOR_FIELDS = frozenset({"id", "revision"})
OUTCOME_FIELDS = frozenset({"case_id", "status", "output", "error"})
EVALUATORS = {"exact-match": 1}
CASE_STATUSES = ("PASS", "FAIL", "ERROR", "NOT_RUN")
SUMMARY_FIELDS = frozenset(
    {"pass_count", "fail_count", "error_count", "not_run_count", "total", "pass_rate", "coverage"}
)


def prepare_inputs(dataset: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Rejecting seam: the inference-input projection (never ground truth)."""
    raise NotImplementedError(NOT_IMPLEMENTED)


def evaluate(
    dataset: Mapping[str, Any],
    evaluator: Mapping[str, Any],
    outcomes: Sequence[Mapping[str, Any]],
    *,
    definition_digest: str,
) -> dict[str, Any]:
    """Rejecting seam: per-case results and the fixed-denominator summary."""
    raise NotImplementedError(NOT_IMPLEMENTED)


def compare(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Rejecting seam: comparison of two results of the same dataset and evaluator."""
    raise NotImplementedError(NOT_IMPLEMENTED)


def canonical_json(document: Mapping[str, Any]) -> str:
    """Rejecting seam: canonical UTF-8 JSON (sorted keys, compact separators, one LF)."""
    raise NotImplementedError(NOT_IMPLEMENTED)
