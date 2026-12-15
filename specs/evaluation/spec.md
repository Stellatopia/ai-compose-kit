# Evaluation

Status: candidate specification under Owner-authorized isolated implementation (no formal approval yet); candidate contract from [Work Package V](https://github.com/Stellatopia/ai-compose-kit/issues/47#issuecomment-7695627193), the [coding handoff](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668) and the [Owner resolution](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709912876). Requirements: [AI-F53](https://github.com/Stellatopia/ai-compose-kit/issues/47), [AI-F54](https://github.com/Stellatopia/ai-compose-kit/issues/48), [AI-F55](https://github.com/Stellatopia/ai-compose-kit/issues/49), [AI-F56](https://github.com/Stellatopia/ai-compose-kit/issues/50), [AI-F57](https://github.com/Stellatopia/ai-compose-kit/issues/51). Implementation follows applicable Design Ready. Independent Python callable; no model is called; the runtime-backed experiment adapter follows the Runtime package.

## V-01 — Dataset

A closed object with exactly `dataset_id` (nonblank string), `revision` (strict integer `>= 1`) and `cases`: a non-empty list of closed objects with exactly `case_id` (nonblank string, unique), `input` (string: what is sent to the agent) and `expected` (string: the separate ground truth). The dataset's content digest is the SHA-256 of its canonical JSON (UTF-8, sorted keys, compact separators, non-ASCII kept literal, no trailing line feed). Empty cases, a duplicate id or any other shape is `INVALID_INPUT`; a zero denominator is never fabricated.

## V-02 — Evaluator

A closed object with exactly `id` and `revision`. The only supported evaluator is `{"id": "exact-match", "revision": 1}`: a case passes when the supplied output equals `expected` by literal string equality — no trimming, normalization or model. Another `id` is `UNSUPPORTED_POLICY`; another `revision` or any other shape is `INVALID_INPUT`. Domain-specific scoring stays external.

## V-03 — Outcomes and projection

Outcomes are a list of closed objects with exactly `case_id`, `status` (`ok` or `error`), `output` (string, present only for `ok`) and `error` (a stable code string, present only for `error`). A `case_id` that is not in the dataset, a repeated `case_id`, or a shape mismatch is `INVALID_INPUT`. A dataset case with no outcome is `NOT_RUN`; no output is fabricated for it.

`prepare_inputs(dataset)` returns, in dataset order, exactly `[{case_id, input}]`. Ground truth never enters it.

## V-04 — Result

`evaluate(dataset, evaluator, outcomes, *, definition_digest)` returns exactly `dataset_id`, `dataset_revision`, `dataset_digest`, `evaluator`, `definition_digest`, `cases` and `summary`. Each case result is `{case_id, status, reason}` with `status` one of `PASS`, `FAIL`, `ERROR`, `NOT_RUN` and a literal `reason` (`null` for `PASS`, `MISMATCH`, `OUTCOME_ERROR`, `NOT_RUN`). The summary is exactly `pass_count`, `fail_count`, `error_count`, `not_run_count`, `total`, `pass_rate`, `coverage`, with `total` the number of dataset cases (the only denominator), `pass_rate = pass_count / total` and `coverage = (total - not_run_count) / total`. Failures, errors and runs that never happened stay in the denominator.

`canonical_json(document)` is UTF-8 JSON with sorted keys, compact separators and one trailing line feed; the same document always yields the same text.

## V-05 — Comparison

`compare(baseline, candidate)` accepts two results with the same `dataset_id`, `dataset_revision`, `dataset_digest`, `evaluator` and case ids; the `definition_digest` may differ (that is the point of comparing). Anything else is `INVALID_INPUT` — incomparable revisions are rejected, never reported as uplift. It returns exactly `dataset_id`, `dataset_revision`, `evaluator`, `baseline_definition_digest`, `candidate_definition_digest`, `baseline_pass_rate`, `candidate_pass_rate` and `delta = candidate_pass_rate - baseline_pass_rate`.

## Non-goals

An LLM judge, semantic or domain scoring, dataset storage or registry, runtime execution, automatic experiments, excluding failures from a denominator.

## Open for the Product Lead

The result envelope field names (`dataset_digest`, `reason` literals, the `compare` shape) are fixed here because the handoff text is truncated at source; confirm or amend.
