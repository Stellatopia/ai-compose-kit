# Runtime foundation

Status: proposed living specification; first-slice scope confirmed by [Owner R1/R2](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7692630550); candidate contract from [7692134298](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692134298) and [7692953201](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692953201). Implementation authorization takes effect only after applicable Design Ready approval. Requirements: [AI-F23](https://github.com/Stellatopia/ai-compose-kit/issues/17), [AI-F24](https://github.com/Stellatopia/ai-compose-kit/issues/18), [AI-F25](https://github.com/Stellatopia/ai-compose-kit/issues/19), [AI-F26](https://github.com/Stellatopia/ai-compose-kit/issues/20), [AI-F29](https://github.com/Stellatopia/ai-compose-kit/issues/23).

## Scope and public contract

One synchronous one-shot Run of an immutable AI-F16 definition revision against a fresh private OpenCode V2.5.0 session, default-deny with no tools or side effects, returning one terminal RunResult. Provided as a Python library function and one CLI command. No persistent session or resume, public service or API, Studio UI, durable run store, registry, provider framework, automatic retry, multi-turn, external or paid provider, tool execution, or artifact export in this slice. This delivers the first slice of F25 and F29, not their full scope.

### F23-01 — Request

A closed JSON object. Exactly: `schema_version` integer `1` (not boolean); `request_id` nonblank string of at most 128 UTF-8 bytes; `model` a string in the F16 short form `provider/model[#variant]`; `prompt` nonblank valid Unicode of at most 65536 UTF-8 bytes; `timeout_s` strict integer `1..120` (not boolean, not float). `hard_token_limit` and `hard_cost_limit` are recognized only to be refused. Any other key, any type or bound violation is `INVALID_INPUT`. There is no implicit, default or latest model: omitting `model` is `INVALID_INPUT`.

The validated bundle is separate bytes, validated with the unchanged F16 `parse_and_validate_bundle`; its canonical bytes and SHA-256 are the definition identity and are never mutated.

### F23-02 — Run result

Exactly: `status` one of `rejected`, `succeeded`, `failed`, `cancelled`, `timed_out`; `error` a stable code or null; `request_id`; `definition_id`; `definition_revision`; `definition_digest`; `harness` `{id, version}`; `model` the effective nonsecret selection; `session_id` when a native session was observed, else null; `elapsed_ms`; `usage` an observed measured object or null; `cleanup` one of `verified`, `unverified`, `failed`, `not_started`; `output` present only when `status` is `succeeded`. Unknown usage is null. No hard-budget conclusion is drawn from step counts, estimates or absent usage.

### F23-03 — Terminal state machine

Preflight rejection produces `rejected` with no native spawn. An admitted Run reaches exactly one terminal outcome. If cancellation is raised before admission it wins and nothing is spawned. After admission the first observed authoritative terminal cause wins; concurrent cancel, deadline and native-terminal signals are serialized so that no later signal rewrites the outcome. `succeeded` requires all of: a native terminal outcome correlated to the admitted session, a supported exit, no protocol, limit or policy failure, and verified owned cleanup. Timeout and cancellation never yield success. Uncertain cleanup yields `failed`/`CLEANUP_FAILED` and no output. A zero exit without terminal evidence is not success.

### F23-04 — Stable errors

`INVALID_INPUT`, `UNSUPPORTED_VERSION` (F16 codes reused), `UNAUTHORIZED`, `UNSUPPORTED_POLICY`, `HARNESS_UNAVAILABLE`, `HARNESS_PROTOCOL`, `HARNESS_FAILED`, `OUTPUT_LIMIT`, `CANCELLED`, `TIMEOUT`, `CLEANUP_FAILED`. Preflight uses the first five only. Messages never contain the prompt, raw native stderr or a credential.

### F23-05 — Cancellation and deadline

The deadline is monotonic and covers spawn, read and settle; `timeout_s` is an explicit bound with no default. Cleanup grace is bounded separately from the deadline. Cancellation is checked before admission and observed during the run; both are first-class terminal causes.

### F24-01 — Native binding

The harness is the exact pinned OpenCode V2.5.0. The requested, stored and authorized models are compared as exact parsed provider/model/variant tuples; any mismatch, alias or fallback is `UNAUTHORIZED`. A profile that is disabled or `subagent`-only is `UNAUTHORIZED` for a top-level Run. `hidden` is display metadata and has no permission meaning.

### F24-02 — Effective policy

The effective policy is generated, minimal and denies all tool and side-effect capability. Stored `allow` rules never grant effective authority and the immutable bundle is never rewritten. The runtime root configuration is allowlisted and separate from the F16 bytes. No ambient config, credentials, skills, plugins, saved approvals, discovered or shared server is used. If deny-all cannot be verified for the pinned version, execution is held rather than bypassed.

### F24-03 — Authority

The runtime authority is a trusted integration input supplied by the local application or operator, never a field of the request. It binds the model and the synthetic provider endpoint. A caller string principal, URL, model, command or config is not authentication. Credentials are runtime-only, excluded from argv, persisted config, output, errors and traces.

### F25-01 — Session

Each Run creates one fresh private native session and closes it. No session is reused, resumed or discovered. `session_id` is recorded only as observation and is never an authorization or lookup primitive.

### F25-02 — Output bounds

Combined native stdout and stderr are capped at 2 MiB, counted as streamed before any parse; result text is capped at 256 KiB. Exceeding either is `OUTPUT_LIMIT` and never succeeds. Internal overrides exist only for negative test controls.

### F26-01 — CLI

`run` reads the bundle and prompt from stdin with an explicit model and timeout, and prints exactly one bounded JSON RunResult. Exit `0` success, `2` invalid, unsupported or preflight authorization failure, `4` admitted failure, `5` cancelled, `6` timeout. Existing F16 commands and exit codes are unchanged. The prompt never appears on argv.

### F29-01 — Usage

`usage` reports only natively measured values with their source, or null. Hard token or cost limits are not supported in this slice and are refused before any spawn as `UNSUPPORTED_POLICY`.

## Non-goals

Multi-turn or persistent sessions, Studio, public API, durable run history, artifact references, automatic retry, generalized event system, multi-harness, external tools or MCP, live or paid providers, hard budget enforcement.

## Open native evidence

The pinned executable is not present on the assigned node and could not be acquired. Standalone lease behaviour, effective configuration, ambient-discovery negative controls, deterministic loopback provider behaviour, timeout/cancel/cleanup and bounded output are therefore not yet runtime-verified. The contained-process contract above is source-backed from the pinned upstream commit and must be confirmed by actual capture before any value in it is treated as proven. See [test design](test-design.md).
