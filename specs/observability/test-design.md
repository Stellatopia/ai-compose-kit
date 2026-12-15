# Observability test design

Status: candidate protected test baseline for [the specification](spec.md). Not approved. Oracles are literal and fixed in [fixtures/trace.json](fixtures/trace.json) and `tests/test_observability_contract.py`.

## Lanes

- **Component lane** (`tests/test_observability_contract.py`): pure, deterministic, in memory, no process. The events are a synthetic fixture and are never evidence of native correlation or of reported usage.
- **Native lane** (not formed): actual run/model/tool correlation and reported usage checked against real captures.

## Expected state before Design Ready approval

On the baseline branch `586ae687` every `test_o*` case is a behavior Red (`NotImplementedError` on the named seam). On the implementation branch the seam guard is retired and every other oracle is expected Green. The fixture guard (64 lowercase hex digests) is Green on both. Not executed on the cloud node (CI-only; the repository workflow does not trigger for this branch) — an expectation, not an observed result.

## Cases

Fixture: scope `(app, owner-x)`; run `R` with root `R-root` (`run`, 200 ms, `ok`), model child `M` (usage `{input_tokens: 0, output_tokens: null, source: "native"}`, cost `null`), tool child `T` (`failed`, error `TOOL_DENIED`).

| Case | Oracle |
| --- | --- |
| ingest root, M, T in that order | `inserted`, `inserted`, `inserted`; `query("R")` returns exactly those three events, in ingest order |
| `summarize("R")` | `{run_id: "R", model_calls: 1, tool_calls: 1, elapsed_ms: 200, input_tokens: 0, output_tokens: null, cost: null}` — latency exact; known zero kept; unknown not coerced; unknown cost null |
| summary of a run with no model event | `input_tokens` and `output_tokens` both `null`, `model_calls` 0 |
| summary when a second model event reports known `output_tokens` but M is unknown | `output_tokens` `null` (any unknown makes the total unknown); `model_calls` 2 |
| repeated exact event | `unchanged`; still one record with that id |
| same `event_id`, different content | `INVALID_INPUT`; the stored record is unchanged |
| second root for run `R` | `INVALID_INPUT`; query still shows one root |
| child before its root (orphan) | `INVALID_INPUT`; nothing stored |
| child whose `parent_id` is another child | `INVALID_INPUT` |
| child naming another `run_id` or another `definition_digest` than its root | `INVALID_INPUT` |
| unknown field `prompt`, `stderr`, `owner` | `INVALID_INPUT` |
| `error` carrying raw text, a path, or the fixture canary | `INVALID_INPUT` |
| `error` `TOOL_DENIED`, `RUN_FAILED_2` | accepted |
| `usage` with negative, boolean or float count; missing `source`; unknown field | `INVALID_INPUT` |
| `cost` with negative or non-decimal amount, lowercase or 4-letter currency | `INVALID_INPUT` |
| `status` outside the closed set; `elapsed_ms` negative or float | `INVALID_INPUT` |
| `schema_version` `2` or `True`; digest not 64 lowercase hex | `INVALID_INPUT` |
| ingest with another owner's or application's scope | `UNAUTHORIZED`; nothing stored |
| query/summarize with a foreign scope, or an unknown run | `UNAUTHORIZED`; no output in either case (same code) |
| `export()` after the three ingests | three lines, each `json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n"`, in ingest order; repeating `export()` gives the identical text; contains only this scope |
