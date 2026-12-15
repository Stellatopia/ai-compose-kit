# Evaluation test design

Status: candidate protected test baseline for [the specification](spec.md). Not approved. Oracles are literal and fixed in [fixtures/evaluation.json](fixtures/evaluation.json) and `tests/test_evaluation_contract.py`. Tests against fixtures do not claim native runtime execution.

## Lanes

- **Component lane** (`tests/test_evaluation_contract.py`): pure, deterministic, no process, no model. Outcomes are supplied literally.
- **Native lane** (not formed): the same dataset and evaluator applied to outputs of an actual authorized run after the Runtime package.

## Expected state before Design Ready approval

On the baseline branch `e468f2de` every `test_v*` case is a behavior Red (`NotImplementedError` on the named seam). On the implementation branch the seam guard is retired and every other oracle is expected Green. The fixture guard is Green on both. Not executed on the cloud node (CI-only; the repository workflow does not trigger for this branch) — an expectation, not an observed result.

## Cases

Fixture: dataset `tech-review-001` revision 1, four cases `c1..c4`; evaluator `exact-match` revision 1.

| Case | Oracle |
| --- | --- |
| baseline outcomes (OK, READY, `DONE ` with a trailing space, error) | cases `PASS, PASS, FAIL, ERROR`; summary `2/1/1/0`, `total` 4, `pass_rate` 0.5, `coverage` 1.0 |
| candidate outcomes (c3 fixed) | cases `PASS, PASS, PASS, ERROR`; `pass_rate` 0.75 |
| `compare(baseline, candidate)` | `delta` 0.25 (`0.75 - 0.5`), both pass rates and both definition digests reported |
| outcome with no outcome for `c4` | `c4` is `NOT_RUN`, `not_run_count` 1, `coverage` 0.75, `total` still 4, no output present for it |
| `prepare_inputs(dataset)` | exactly `[{case_id, input}]` in dataset order; the ground-truth canary `GT-CANARY-7781` is absent from the projection |
| c3 baseline output | `FAIL` with reason `MISMATCH` — literal equality, no trim |
| error outcome | `ERROR` with reason `OUTCOME_ERROR` |
| re-evaluating the same supplied outcomes | an identical result; `canonical_json` of it is byte-identical across runs |
| `canonical_json` | sorted keys, compact separators, one trailing `\n` |
| `dataset_digest` in a result | the SHA-256 of the dataset's canonical JSON, computed independently in the test |
| dataset: empty cases, duplicate `case_id`, missing `expected`, unknown field (`authorized`, `owner`), `revision` `0`/`True`/`1.0`, blank `dataset_id` | `INVALID_INPUT` |
| evaluator: `id` `llm-judge` or `semantic` | `UNSUPPORTED_POLICY` |
| evaluator: `revision` `2`, `True`; unknown field; missing `revision` | `INVALID_INPUT` |
| outcomes: unknown `case_id`, repeated `case_id`, `ok` without `output`, `error` without `error`, unknown field, status `done` | `INVALID_INPUT` |
| `compare` of results with a different dataset revision, a different dataset content, or a different evaluator revision | `INVALID_INPUT` (incomparable), never a delta |
| `compare(baseline, baseline)` | `delta` 0.0 |
