# Context and session memory test design

Status: candidate protected test baseline for [the specification](spec.md). Not approved. Oracles are literal and fixed independently of any implementation in [fixtures/context-memory.json](fixtures/context-memory.json) and in `tests/test_context_memory_contract.py`.

## Lanes

- **Component lane** (`tests/test_context_memory_contract.py`): pure, deterministic, no process, no I/O beyond reading the fixture file. Expiry cases use a fake clock only; no real time is measured.
- **Native lane** (not formed): a real tokenizer for a token unit, and the actual runtime/history integration with A/S. No case here is evidence for it.

## Expected state before Design Ready approval

Every `test_c*` and `test_m*` case is a behavior Red: `NotImplementedError` on the named seam (`context.NOT_IMPLEMENTED`, `memory.NOT_IMPLEMENTED`). The two `test_oracle_*` guards are Green: the fixture's sizes are exact UTF-8 byte counts (B is 4 bytes and 2 codepoints), and both seams raise with their named marker. There are no import, collection or fixture errors.

**Not executed on the cloud node** (CI-only restriction) and the repository workflow does not trigger for this branch: this expectation is not an observed result and none is claimed.

## Context assembly cases

### C-03 — prefix selection (literal fixture)

| Case | Oracle |
| --- | --- |
| A `abc` (3), B `四x` (4), C `yz` (2), budget 7 | selected `[A, B]`, `used` 7, dropped `[{C, BUDGET}]` |
| budget 9 (exact boundary) | selected `[A, B, C]`, `used` 9, dropped `[]` |
| budget 5 | selected `[A]`, `used` 3, dropped `[{B, BUDGET}, {C, BUDGET}]` — proves bytes, not codepoints (B would fit as 2) |
| budget 2 (first eligible item oversize) | selected `[]`, `used` 0, dropped `[{A, BUDGET}, {B, BUDGET}, {C, BUDGET}]` — prefix stops, all dropped, nothing truncated |
| budget 0 | selected `[]`, `used` 0, all `BUDGET` |
| empty items, budget 0 | `{selected: [], dropped: [], used: 0, budget: 0, unit: "utf8_bytes"}` |
| unauthorized `U` before, between and after eligible items, budget 7 | selected `[A, B]`; dropped `[{U, UNAUTHORIZED}, {U, UNAUTHORIZED}]`; the text and the source id of `U` appear nowhere in the result |
| unauthorized item after the overrun | dropped `BUDGET` (the prefix has stopped; nothing later is re-evaluated) |
| budget 9 | `selected == [A, B, C]` exactly as supplied: id, order, `version` 2 and `locator` of B preserved |
| any call | the input items are not mutated |

### C-02 — budget and unit

| Case | Oracle |
| --- | --- |
| `budget` `True`, `-1`, `7.0`, `"7"`, `None` | `INVALID_INPUT` |
| `unit` `None`, `True` | `INVALID_INPUT` |
| `unit` `tokens`, `estimated_tokens`, `""`, `UTF8_BYTES` | `UNSUPPORTED_POLICY` — no tokenizer is supported for a hard budget; an estimate is never enforcement |

### C-01 — input shape and authority

| Case | Oracle |
| --- | --- |
| duplicate id, blank id, missing/non-string text, unknown field, missing/blank scope | `INVALID_INPUT` |
| source missing version, version `0` or `True`, blank source id or owner, unknown source field | `INVALID_INPUT` |
| item not an object; items not a list | `INVALID_INPUT` |
| source with blank owner, even when the allowlist names it | `INVALID_INPUT` (authority cannot legitimize a malformed identity) |
| B (version 2) against an allowlist holding version 1 | dropped `UNAUTHORIZED`; the version is never rewritten to fit |
| empty allowlist | nothing selected; all `UNAUTHORIZED` |
| every `INVALID_INPUT` message | carries the stable code only; no item text |

## Session memory cases

Scope tuples: `X_A = (app, owner-x, session-a)`, `X_B`, `Y_A = (app, owner-y, session-a)`, `OTHER_APP`.

| Case | Oracle |
| --- | --- |
| append `t1`, `t2`; list | `["t1", "t2"]` in append order, texts intact |
| owner Y, session B, other application: list, append, delete | `UNAUTHORIZED` each; X_A's turns unchanged |
| close, then list, append, delete | `UNAUTHORIZED` each |
| closed scope, foreign scope, never-opened scope | same `UNAUTHORIZED` code and message — indistinguishable |
| fake clock: open at t0; list at t0+59.999; list/append at t0+60 | works; then `UNAUTHORIZED` (expiry at `>= ttl_s`, fixed) |
| append at t0+50, list, then t0+60 | two turns listed; then `UNAUTHORIZED` (no refresh) |
| list, append, delete without open | `UNAUTHORIZED` |
| open twice | `INVALID_INPUT` |
| open again after expiry | allowed; the new session lists `[]` |
| duplicate `turn_id` | `INVALID_INPUT`; the first turn is unchanged |
| malformed turn (unknown field, missing text, blank or non-string id) | `INVALID_INPUT`; nothing stored |
| `max_turns` 2, third append | `INVALID_INPUT`; exactly `["t1", "t2"]` stored |
| `max_bytes` 1024: 1023 bytes, then a 4-byte turn | `INVALID_INPUT`; only `t1` stored (UTF-8 bytes) |
| bounds `True`, negative, float; `ttl_s` negative or float | `INVALID_INPUT` |
| delete `t1` of `["t1", "t2"]` | `["t2"]`; the id `t1` can be appended again |
| delete of an unknown turn id | `INVALID_INPUT` |
| sessions A and B of one owner, same `turn_id` | ids scoped per session; each list shows only its own text |

## Native cases (to be formed later)

A token unit backed by an explicitly named supported tokenizer with its identity recorded; actual history replay/reuse with the Runtime and Session packages.
