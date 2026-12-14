# Runtime foundation

Status: proposed living specification; first-slice scope confirmed by [Owner R1/R2](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7692630550); candidate contract from [7692134298](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692134298) and [7692953201](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692953201). Implementation authorization takes effect only after applicable Design Ready approval. Requirements: [AI-F23](https://github.com/Stellatopia/ai-compose-kit/issues/17), [AI-F24](https://github.com/Stellatopia/ai-compose-kit/issues/18), [AI-F25](https://github.com/Stellatopia/ai-compose-kit/issues/19), [AI-F26](https://github.com/Stellatopia/ai-compose-kit/issues/20), [AI-F29](https://github.com/Stellatopia/ai-compose-kit/issues/23).

## Scope and public contract

One synchronous one-shot Run of an immutable AI-F16 definition revision against a fresh private OpenCode V2.5.0 session, default-deny with no tools or side effects, returning one terminal RunResult. Provided as a Python library function and one CLI command. No persistent session or resume, public service or API, Studio UI, durable run store, registry, provider framework, automatic retry, multi-turn, external or paid provider, tool execution, or artifact export in this slice. This delivers the first slice of F25 and F29, not their full scope.

### F23-01 — Request

A closed JSON object. Exactly: `schema_version` integer `1` (not boolean); `request_id` nonblank string of at most 128 UTF-8 bytes; `model` a string in the F16 short form `provider/model[#variant]`; `prompt` nonblank valid Unicode of at most 65536 UTF-8 bytes; `timeout_s` strict integer `1..120` (not boolean, not float). Text bounds are counted in strict UTF-8 bytes; an unpaired surrogate is `INVALID_INPUT`. `hard_token_limit` and `hard_cost_limit` are recognized only to be refused, by presence — even when null — as `UNSUPPORTED_POLICY`. A key that would select an endpoint, executable, configuration, environment, credential, binding or driver is not part of the closed request and is `INVALID_INPUT`. Any other key, any type or bound violation is `INVALID_INPUT`. There is no implicit, default or latest model: omitting `model` is `INVALID_INPUT`.

The validated bundle is separate bytes, validated with the unchanged F16 `parse_and_validate_bundle`; its canonical bytes and SHA-256 are the definition identity and are never mutated.

### F23-02 — Run result

Exactly: `status` one of `rejected`, `succeeded`, `failed`, `cancelled`, `timed_out`; `error` a stable code or null; `request_id`; `definition_id`; `definition_revision`; `definition_digest`; `harness` `{id, version}`; `model` the effective nonsecret selection; `session_id` when a native session was observed, else null; `elapsed_ms`; `usage` an observed measured object or null; `cleanup` one of `verified`, `unverified`, `failed`, `not_started`; `output` present only when `status` is `succeeded`; `cause` the stable code of an earlier terminal cause retained behind a cleanup failure, else null. Unknown usage is null. No hard-budget conclusion is drawn from step counts, estimates or absent usage.

### F23-03 — Terminal state machine

Preflight rejection produces `rejected` with no native spawn. An admitted Run reaches exactly one terminal outcome. If cancellation is raised before admission it wins and nothing is spawned. After admission the first observed authoritative terminal cause wins; concurrent cancel, deadline and native-terminal signals are serialized so that no later signal rewrites the outcome. `succeeded` requires all of: a native terminal outcome correlated to the admitted session, a supported exit, no protocol, limit or policy failure, and verified owned cleanup. Timeout and cancellation never yield success. Uncertain or failed cleanup yields `failed`/`CLEANUP_FAILED` and no output; when another terminal cause was observed first, its stable code is kept in `cause` and never its native text, so no later signal turns the outcome into a success. A nominal success with a nonzero or unknown exit is `HARNESS_FAILED`. A zero exit without terminal evidence is `HARNESS_PROTOCOL`. A native terminal is correlated to the admitted Run only when every observed native event names the session the driver admitted; a foreign, mixed or absent session id is `HARNESS_PROTOCOL`. Native stdout and stderr are counted as streamed; a terminal that carries no result text is `HARNESS_PROTOCOL` in this text-output slice.

### F23-04 — Stable errors

`INVALID_INPUT`, `UNSUPPORTED_VERSION` (F16 codes reused), `UNAUTHORIZED`, `UNSUPPORTED_POLICY`, `HARNESS_UNAVAILABLE`, `HARNESS_PROTOCOL`, `HARNESS_FAILED`, `OUTPUT_LIMIT`, `CANCELLED`, `TIMEOUT`, `CLEANUP_FAILED`. Preflight uses the first five only. Messages never contain the prompt, raw native stderr or a credential.

### F23-05 — Cancellation and deadline

The deadline is monotonic and covers spawn, read and settle; `timeout_s` is an explicit bound with no default. Cleanup grace is bounded separately from the deadline. Cancellation is checked before admission and observed during the run; both are first-class terminal causes.

### F24-01 — Native binding

The harness is the exact pinned OpenCode V2.5.0. The requested, stored and authorized models are compared as exact parsed provider/model/variant tuples; any mismatch among the three, alias or fallback is `UNAUTHORIZED`. A profile that is disabled or `subagent`-only is `UNAUTHORIZED` for a top-level Run. `hidden` is display metadata and has no permission meaning.

### F24-02 — Effective policy

The effective policy is generated, minimal and denies all tool and side-effect capability. Stored `allow` rules never grant effective authority and the immutable bundle is never rewritten. The runtime root configuration is allowlisted and separate from the F16 bytes. No ambient config, credentials, skills, plugins, saved approvals, discovered or shared server is used. If deny-all cannot be verified for the pinned version, execution is held rather than bypassed.

### F24-03 — Authority

The runtime authority is a trusted integration input, never a field of the request and never assembled by a caller: only the trusted local composition root builds it, from an explicit operator-selected verified synthetic binding and the contained driver that binding names, and it binds the exact parsed model. The public Run function takes no execution callback and no proof booleans; the contained driver is reached only through a module-private seam that is also the component test injection point. An authority object is not authentication against arbitrary code running in the same process. In this slice it carries no real secret: a credential is a runtime-only synthetic canary that reaches the driver and is never returned, logged or placed in a result, error or trace. A caller string principal, URL, model, command or config is not authentication. Credentials are runtime-only, excluded from argv, persisted config, output, errors and traces.

### F25-01 — Session

Each Run creates one fresh private native session and closes it. No session is reused, resumed or discovered. `session_id` is recorded only as observation and is never an authorization or lookup primitive.

### F25-02 — Output bounds

Combined native stdout and stderr are capped at 2 MiB, counted as streamed before any parse; result text is capped at 256 KiB. Exceeding either is `OUTPUT_LIMIT` and never succeeds. Internal overrides exist only for negative test controls.

### F26-01 — CLI

`run` takes the bundle as an explicit local operator-selected regular file (`--bundle FILE`; `-` is usage), the prompt as bounded UTF-8 on stdin only, and requires `--request-id ID`, `--model MODEL` and `--timeout-s N`; the trusted local binding is selected explicitly by the composition root, never discovered from the environment (its concrete mechanism follows the native evidence). The bundle and the prompt are never both read from unframed stdin, and the prompt never appears on argv. Preflight puts nothing on stdout and exactly one sanitized JSON error on stderr: exit `2` for invalid, unsupported or preflight authorization failure and for parser usage, `4` when the harness is unavailable, `5` for cancellation before admission. An admitted Run prints exactly one bounded JSON RunResult on stdout with exit `0` success, `4` admitted failure, `5` cancelled, `6` timeout. Existing F16 commands and exit codes are unchanged.

### F29-01 — Usage

`usage` reports only natively measured values with their source, or null. Hard token or cost limits are not supported in this slice and are refused before any spawn as `UNSUPPORTED_POLICY`.

## Non-goals

Multi-turn or persistent sessions, Studio, public API, durable run history, artifact references, automatic retry, generalized event system, multi-harness, external tools or MCP, live or paid providers, hard budget enforcement.

## Open native evidence

The pinned executable is not present on the assigned node and could not be acquired. Standalone lease behaviour, effective configuration, ambient-discovery negative controls, deterministic loopback provider behaviour, timeout/cancel/cleanup and bounded output are therefore not yet runtime-verified. The contained-process contract above is source-backed from the pinned upstream commit and must be confirmed by actual capture before any value in it is treated as proven. See [test design](test-design.md).
