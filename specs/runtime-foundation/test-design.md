# Runtime foundation test design

Status: candidate protected test baseline for [the specification](spec.md). Not approved. Oracles are literal and fixed independently of any implementation. Baseline prepared per [7692134298 §5](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692134298) (T01–T07) and [7692953201](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692953201).

## Lanes

- **Component lane** (`tests/test_runtime_contract.py`): pure, deterministic, no process. A scripted `execute` seam stands in for the contained native driver to exercise preflight, reconciliation and result shaping. It proves contract behaviour only and is never evidence of isolation or of native behaviour.
- **Native lane** (not yet formed): the real pinned OpenCode V2.5.0 inside verified containment with a deterministic loopback synthetic provider. Real native checks are never replaced by the fake process. Blocked until the pinned executable is available; see status below.

## Fixture and oracle provenance

`BUNDLE` is byte-identical to the Product Lead candidate in 7692953201: a `primary`-mode profile, model `fixture/text`, permission `allow *`. It is already canonical, so its F16 canonical digest equals the recorded literal `80789bb0a20e682424b9379b25cf1bb186ab6543ad95874703457724a7337126`. `test_oracle_bundle_is_canonical_under_real_f16_parser` proves this against the real F16 parser at run time; it is the only Green case and guards every digest assertion from drift. Using an `allow *` bundle is deliberate: it makes "stored allow never grants effective authority" a real negative control.

## Component cases

### T01 — F23 input contract

| Case | Oracle |
| --- | --- |
| valid request | `succeeded`, literal output, `definition_digest` = literal, id/revision, `session_id` `s-01`, `usage` null, exactly one spawn carrying `no_tools` |
| bundle `{}` | `rejected`/`INVALID_INPUT`, zero spawns |
| harness version `2.6.0` | `rejected`/`UNSUPPORTED_VERSION`, zero spawns |
| `timeout_s` `True`, `0`, `121`, `10.0` | `rejected`/`INVALID_INPUT`, zero spawns |
| prompt 65537 bytes, blank | `rejected`/`INVALID_INPUT`, zero spawns |
| `request_id` blank, 129 bytes | `rejected`/`INVALID_INPUT`, zero spawns |
| unknown key, `schema_version` `2` or `True`, object model | `rejected`/`INVALID_INPUT`, zero spawns |
| `hard_token_limit` | `rejected`/`UNSUPPORTED_POLICY`, zero spawns |
| `model` omitted | `rejected`/`INVALID_INPUT`, zero spawns (no implicit selection) |
| bundle bytes | unchanged after the call |

### T02 — F24 binding and authorization

| Case | Oracle |
| --- | --- |
| authority `None` | `rejected`/`UNAUTHORIZED`, zero spawns |
| request model differs from bundle | `rejected`/`UNAUTHORIZED` |
| authority model differs from bundle | `rejected`/`UNAUTHORIZED` |
| profile `disabled` | `rejected`/`UNAUTHORIZED` |
| profile `subagent`-only | `rejected`/`UNAUTHORIZED` |
| `allow *` bundle | spawn record still carries `no_tools` true, `allow_tools` false |
| credential canary in authority | canary absent from result and spawn record |

### T04 — F25 result and terminal evidence

| Case | Oracle |
| --- | --- |
| cancelled before admission | `rejected`/`CANCELLED`, zero spawns |
| cleanup `unverified` | `failed`/`CLEANUP_FAILED`, no output |
| native terminal `failed`, exit `1` | `failed`/`HARNESS_FAILED`, no output |
| exit `0`, no terminal evidence | not `succeeded`, no output |
| foreign `session_id` | `failed`/`HARNESS_PROTOCOL`, no output |
| unknown terminal token, malformed event text | `failed`/`HARNESS_PROTOCOL`, no output |
| output 256 KiB + 1 | `failed`/`OUTPUT_LIMIT`, no output |
| empty output on `succeeded` terminal | `failed`/`HARNESS_PROTOCOL`, no output |

### F26-01 — CLI

| Case | Oracle |
| --- | --- |
| `run` with a prompt (not a bundle) on stdin | stdout begins with a JSON object, exit `2`, body `rejected`/`INVALID_INPUT`, prompt absent from stderr |

The CLI oracle is the presence of the result document, so a missing `run` command is a behaviour Red on the seam rather than a parse error.

## Current result (component lane, exact base `62a7ce95`)

`35 failed, 1 passed`. All 35 failures are behavioural: 34 raise `NotImplementedError: runtime foundation is not implemented` on the named seam, 1 fails the CLI result-document assertion. There are no import, collection or fixture errors. `tests/test_definition_contract.py` is unchanged at `223 passed`. `ruff check` passes for `ai_compose_kit` and `tests`. The repository CI runs only `test_definition_contract.py`, so this file does not alter CI state.

## Native cases (to be formed before Design Ready can be complete)

### T03 — F24 actual native standalone
Pinned executable version and digest; private server PID/endpoint/lease inside containment; effective generated root config; synthetic host-environment sentinel, parent config, `AGENTS.md`, skill, plugin and a stale daemon/socket do not leak or attach; two fresh sessions with distinct markers show no cross-session state; native failure and unknown model produce no fallback; a forbidden tool request yields zero effect by independent filesystem/process/network observation.

### T05 — F25 result with real events
Literal success and failure records from real captured JSONL; correlation of admitted run to native session; empty, partial, malformed, foreign and unsupported events from real captures.

### T06 — F25 deadline and cancellation
Actual cancel before and during a run; monotonic deadline against a slow local provider; TERM grace and forced escalation; output flood bounded by streamed counting.

### T07 — F29 cleanup
Process descendants, listener and lease cleanup after normal exit, startup failure and forced termination; no residual owned state.

## Native lane status

| Prerequisite | Status |
| --- | --- |
| Rootless containment, pinned digest, nonroot, no network, read-only rootfs, drop-all, no-new-privileges | **PASS** (facility): uid/gid `65534`, `lo` only, egress denied, DNS fail, rootfs read-only, host home and host sentinel invisible, `Seccomp 2`, `NoNewPrivs 1`, zero residual containers |
| Pinned OpenCode V2.5.0 executable | **MISSING**: no binary on the node; release and registry egress unreachable; no global install attempted |
| A1 standalone lease and ambient negative controls | **NOT TESTED** |
| A2 deterministic loopback provider, two sessions, failure, tool denial | **NOT TESTED** |
| A3 timeout, cancel, cleanup, bounded output | **NOT TESTED** |

The native lane is held, not waived. The specification's process contract remains source-backed until actual capture confirms it.
