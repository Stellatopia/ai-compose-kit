# Evaluation architecture

Status: proposed architecture for AI-F53–F57 first slice (Work Package V preparation). Sources: [#47 7695627193](https://github.com/Stellatopia/ai-compose-kit/issues/47#issuecomment-7695627193), [#2 7709560668](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668), [#2 7709912876](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709912876). Implementation follows applicable Design Ready; the seams in this package raise and carry no behaviour.

## Boundary and ownership

The Evaluation module owns the dataset and evaluator contracts, the input projection, deterministic scoring of supplied outcomes, the fixed-denominator summary and comparison. It does not own a model, a runtime, dataset storage or domain scoring. An application supplies the dataset, the evaluator and the outcomes — from any producer — and receives results.

The ground truth is held by the evaluator and never leaves it into an inference input: `prepare_inputs` is the only path from dataset to agent input and it projects `case_id` and `input` only.

## Composition

Dataset -> `prepare_inputs(dataset)` -> `[{case_id, input}]`. Dataset + evaluator + outcomes + `definition_digest` -> `evaluate(...)` -> result. Result + result -> `compare(baseline, candidate)`. Any document -> `canonical_json(document)`.

- Scoring is literal equality of the supplied output and the expected string; no trimming, no model.
- The denominator is the number of dataset cases. `FAIL`, `ERROR` and `NOT_RUN` all stay in it; coverage is reported separately.
- Comparison requires the same dataset content digest and evaluator; a different definition digest is allowed and reported on both sides.

## Contract

`prepare_inputs(dataset) -> [{case_id, input}]`; `evaluate(dataset, evaluator, outcomes, *, definition_digest) -> {dataset_id, dataset_revision, dataset_digest, evaluator, definition_digest, cases, summary}`; `compare(baseline, candidate) -> {dataset_id, dataset_revision, evaluator, baseline_definition_digest, candidate_definition_digest, baseline_pass_rate, candidate_pass_rate, delta}`; `canonical_json(document) -> str`.

Failures use the stable public codes `INVALID_INPUT` and `UNSUPPORTED_POLICY`; this package adds no CLI.
