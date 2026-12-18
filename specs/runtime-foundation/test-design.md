# Runtime foundation test design

Status: candidate protected test baseline for [the specification](spec.md). Not approved. Oracles are literal and fixed independently of any implementation. Baseline prepared per [7692134298 §5](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692134298) (T01–T07) and [7692953201](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692953201).

## Lanes

- **Component lane** (`tests/test_runtime_contract.py`): pure, deterministic, no process except the CLI cases. A scripted driver stands in for the contained native driver through the module-private `_run_with_driver` seam; the authority is built by the module-private `_trusted_authority` factory. Observations are the normalized admission/terminal form (`admitted_session_id`, `event_session_ids`, `terminal`, `exit_code`, `output`, `streamed_bytes`, `cleanup`, `usage`, `failure`) — no case labels an invented native event; the exact native schema comes from actual capture. It proves contract behaviour only and is never evidence of isolation or of native behaviour.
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
| unknown key, `schema_version` `2` or `True`, object model, lone surrogate in prompt or `request_id` | `rejected`/`INVALID_INPUT`, zero spawns |
| a key naming endpoint, executable, config, env, credentials, binding or driver | `rejected`/`INVALID_INPUT`, zero spawns |
| prompt of exactly 65536 UTF-8 bytes (multibyte and ASCII) | admitted: exactly one spawn |
| multibyte prompt one byte over 65536 | `rejected`/`INVALID_INPUT`, zero spawns |
| `hard_token_limit`, `hard_cost_limit` — integer or null | `rejected`/`UNSUPPORTED_POLICY`, zero spawns (refused by presence) |
| `model` omitted | `rejected`/`INVALID_INPUT`, zero spawns (no implicit selection) |
| bundle bytes | unchanged after the call |

### T02 — F24 binding and authorization

| Case | Oracle |
| --- | --- |
| authority `None`, or a bare mapping claiming to be one | `rejected`/`UNAUTHORIZED`, zero spawns |
| request model a variant of the bundle model, authority model the base form | `rejected`/`UNAUTHORIZED` (three exact tuple match) |
| request model differs from bundle | `rejected`/`UNAUTHORIZED` |
| authority model differs from bundle | `rejected`/`UNAUTHORIZED` |
| profile `disabled` | `rejected`/`UNAUTHORIZED` |
| profile `subagent`-only | `rejected`/`UNAUTHORIZED` |
| `allow *` bundle | spawn record still carries `no_tools` true, `allow_tools` false |
| credential canary in authority | canary absent from result, spawn record and `repr` |

### R01 — public surface

| Case | Oracle |
| --- | --- |
| public `run` signature | exactly `bundle, request, authority, *, cancellation`; no `execute`, no `cancelled` |
| `RuntimeAuthority(...)` called directly | `TypeError`; the factory with no driver is `ValueError` |

### T04 — F25 result and terminal evidence

| Case | Oracle |
| --- | --- |
| cancelled before admission | `rejected`/`CANCELLED`, zero spawns |
| cleanup `unverified` or `failed` | `failed`/`CLEANUP_FAILED`, no output |
| cleanup `failed` after `HARNESS_FAILED`, failure text carrying native stderr | `failed`/`CLEANUP_FAILED`, `cause` `HARNESS_FAILED`, native text absent |
| nominal success with exit `1` or exit `None` | `failed`/`HARNESS_FAILED`, no output |
| native terminal `failed`, exit `1` | `failed`/`HARNESS_FAILED`, no output |
| exit `0`, no terminal evidence | `failed`/`HARNESS_PROTOCOL`, no output |
| events naming a foreign session, a mix of sessions, or no session | `failed`/`HARNESS_PROTOCOL`, no output |
| events repeating the admitted session | `succeeded`, `session_id` is the admitted one |
| unknown or `unparseable` normalized terminal token | `failed`/`HARNESS_PROTOCOL`, no output |
| result text 256 KiB + 1, or streamed native output 2 MiB + 1 | `failed`/`OUTPUT_LIMIT`, no output |
| result text exactly 256 KiB and streamed output exactly 2 MiB | `succeeded` |
| empty output on `succeeded` terminal | `failed`/`HARNESS_PROTOCOL`, no output |

### F26-01 — CLI

| Case | Oracle |
| --- | --- |
| `--bundle -` | exit `2`, nothing on stdout |
| `--request-id`, `--model` or `--timeout-s` missing | exit `2`, nothing on stdout |
| bundle file holding a prompt | exit `2`, no stdout, one JSON error `INVALID_INPUT` on stderr, prompt never echoed |
| stdin prompt not UTF-8 | exit `2`, one JSON error `INVALID_INPUT` on stderr |
| model differing from the bundle | exit `2`, one JSON error `UNAUTHORIZED` on stderr |
| no operator-selected trusted binding | exit `2`, one JSON error `UNAUTHORIZED` on stderr (no ambient discovery) |

The CLI oracle is the frozen preflight convention (nothing on stdout, exactly one sanitized JSON error on stderr with the stable code). The existing F16 command set answers an unknown command with `USAGE`, so every case except the `--bundle -` usage case is a behaviour Red until `run` exists; the `--bundle -` case can be satisfied by that generic usage path and is not evidence that `run` exists.

## Current result (component lane, exact base `62a7ce95`)

Not executed on the cloud node (CI-only restriction; the repository workflow does not trigger for this branch). Expected: every `test_t*` and `test_cli_*` case a behaviour Red — `NotImplementedError: runtime foundation is not implemented` on the private seam, or a CLI convention the F16 command set does not meet — except the `--bundle -` usage case noted above. Green by construction at this head: the oracle bundle guard and the three R01 structural oracles (public signature, direct construction refused, canary-free `repr`). No import, collection or fixture errors are expected; this has not been run and is not claimed as observed. `tests/test_definition_contract.py` is unchanged at `223 passed`. `ruff check` passes for `ai_compose_kit` and `tests`. The repository CI runs only `test_definition_contract.py` on `design/agent-definition` pushes, so this file does not alter CI state and **PR CI for #62 is NOT RUN** (Lead review R05).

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
