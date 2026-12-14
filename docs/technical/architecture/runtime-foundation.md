# Runtime foundation architecture

Status: proposed architecture for AI-F23/F24/F25/F26/F29 first slice (package A). Scope confirmed by [Owner R1/R2](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7692630550); candidate design and execution package from [Product Lead 7692134298](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692134298) and [7692953201](https://github.com/Stellatopia/ai-compose-kit/issues/17#issuecomment-7692953201); PMO allocation [Collab #14 7699914443](https://github.com/Stellatopia/collab/issues/14#issuecomment-7699914443) item 3. Implementation authorization takes effect only after applicable Design Ready approval and explicit implementation allocation. Requirement: [AI-F23](https://github.com/Stellatopia/ai-compose-kit/issues/17), [AI-F24](https://github.com/Stellatopia/ai-compose-kit/issues/18), [AI-F25](https://github.com/Stellatopia/ai-compose-kit/issues/19), [AI-F26](https://github.com/Stellatopia/ai-compose-kit/issues/20), [AI-F29](https://github.com/Stellatopia/ai-compose-kit/issues/23).

## Boundary and ownership

A Run is one synchronous, one-shot execution of an immutable AI-F16 definition revision against a fresh private OpenCode V2.5.0 session, producing exactly one terminal RunResult. The Runtime owns process lifecycle, deadline, cancellation, bounded output collection and cleanup verification for that single Run. It does not own definitions (AI-F16 store), credentials, durable sessions, run history, workflows, tool authorization or a public service. A caller owns the definition bytes, the request, the trusted runtime authority and any persistence of the returned record.

Security is independent of native agent permissions. The stored native profile is requested behavior, never authorization. The effective policy for the first slice is generated, minimal and denies all tool and side-effect capability; stored `allow` rules cannot broaden it. A caller-supplied principal, URL, model, command or config string is never treated as a grant. The runtime authority is not a request field and cannot be assembled by a caller: the trusted local composition root builds it from an explicit operator-selected verified synthetic binding and the contained driver that binding names (Lead review R01). It is not authentication against arbitrary code in the same process. In the first slice it carries no real secret; a credential is a runtime-only synthetic canary that reaches the driver and is never returned, logged or traced.

## Composition

Caller -> `runtime.run(bundle, request, authority, *, cancellation)` -> preflight -> admitted spawn of the pinned standalone CLI inside containment -> bounded JSONL collection -> terminal reconciliation -> cleanup verification -> RunResult. The CLI command `run` takes an explicit bundle file and a stdin prompt with explicit request id, model and timeout; the composition root selects the trusted binding explicitly. Preflight errors go to stderr as one sanitized JSON document with nothing on stdout; an admitted Run prints one bounded JSON result on stdout (Lead review R02).

- Preflight validates before any native call: exact F16 canonical bytes via `parse_and_validate_bundle` (digest recorded), closed v1 request schema and bounds, exact parsed provider/model/variant tuple match between request, bundle and authority, profile not disabled and not subagent-only, supported policy only, cancellation not already raised. Preflight rejection spawns nothing.
- Execution prefers the actual pinned V2 standalone CLI (`run --format json --standalone`, prompt on stdin) with bounded JSONL collection. The private native API is considered only if the CLI cannot demonstrate terminal outcome, session correlation or cleanup; that comparison is a source-backed decision, not a fallback.
- The native hierarchy is spawned only inside verified containment with a generated allowlisted environment and root config, so ambient credentials, config, skills, plugins, saved approvals, a discovered or shared server and inherited `AGENTS.md` cannot leak in.
- Terminal state machine: preflight rejection -> `rejected`; admitted -> running -> terminating/settling -> exactly one of `succeeded`/`failed`/`cancelled`/`timed_out`. Before admission, cancellation wins. After admission, the first observed authoritative terminal cause wins and races are serialized. Success requires a correlated native terminal outcome, a supported exit, no protocol/limit/policy failure and verified owned cleanup; otherwise it is a failure with a stable code. No partial answer is ever presented as success.
- The contained driver is not a parameter of the public Run: production code reaches it through the authority's binding, and the module-private `_run_with_driver` seam is where component tests inject a scripted driver returning normalized admission/terminal observations. No proof boolean is accepted from a caller, and there is no uncontained fallback.

## Contract

`run(bundle: bytes, request: Mapping, authority: RuntimeAuthority, *, cancellation=None) -> RunResult`.

Closed v1 request: `schema_version` strict int `1`; `request_id` nonblank, at most 128 UTF-8 bytes; `model` an F16-compatible string; `prompt` nonblank valid Unicode at most 65536 UTF-8 bytes; `timeout_s` strict int `1..120`. Text bounds are strict UTF-8 byte counts (an unpaired surrogate is invalid). `hard_token_limit`/`hard_cost_limit` are recognized solely to reject `UNSUPPORTED_POLICY`, by presence even when null; any other unknown field is `INVALID_INPUT`. There is no implicit or latest model selection.

Fixed native output cap 2 MiB combined and result text cap 256 KiB, overridable only internally for negative controls. Deadline is monotonic and covers spawn, read and settle; cleanup grace is separately bounded.

RunResult v1 fields: `status`, `error` (stable code or null), `request_id`, `definition_id`, `definition_revision`, `definition_digest`, harness identity, effective model, `session_id` when observed, `elapsed_ms`, `usage` (observed measured value or null), `cleanup` (`verified`/`unverified`/`failed`/`not_started`), `output` only on success, `cause` (the stable code of an earlier terminal cause kept behind a cleanup failure, else null). Unknown usage is null; no hard-budget claim is ever made from steps, estimates or absent usage.

Stable error codes: `INVALID_INPUT`, `UNSUPPORTED_VERSION` (reuse F16), `UNAUTHORIZED`, `UNSUPPORTED_POLICY`, `HARNESS_UNAVAILABLE`, `HARNESS_PROTOCOL`, `HARNESS_FAILED`, `OUTPUT_LIMIT`, `CANCELLED`, `TIMEOUT`, `CLEANUP_FAILED`. Messages carry no prompt, raw stderr or credential.

CLI `run`: one JSON result on stdout for an admitted invocation; exit `0` success, `2` invalid/unsupported/preflight authorization, `4` admitted failure, `5` cancelled, `6` timeout. F16 command exit codes are unchanged.

## Implementation layout

- `ai_compose_kit/runtime.py`: pure component contract (preflight, reconciliation, result). Currently a rejecting seam.
- `ai_compose_kit/definition.py`, `opencode.py`, `errors.py`: reused unchanged for bundle validation, model tuple semantics and stable codes.
- `ai_compose_kit/__main__.py`: adds only the `run` subcommand.
- Native driver and containment launcher: added only after native evidence is captured; location decided then.
- `specs/runtime-foundation/`: specification, test design, pinned source manifest and native captures.
- `tests/test_runtime_contract.py`: component-lane protected baseline.

Dependency direction stays CLI -> runtime -> F16 pure functions. No HTTP, worker, registry, durable run store or runtime abstraction framework. New production dependencies are not expected; the driver uses the standard library `subprocess`/`selectors`.

## Selected delivery and reuse

Python 3.12+ library and stdlib CLI, consistent with F16. [OpenCode v2.5.0](https://github.com/anomalyco/opencode/releases/tag/v2.5.0), commit e6b216fd824d02493c7696e0dd012ddead3e6135, pinned upstream. Source-backed native primitives (not yet runtime-verified): `run --format json --standalone` starts a private server (`serve --stdio --port 0`, random per-server credential, stdin ownership lease, SIGTERM then forced kill after 3s); prompt is read from stdin; JSONL text/tool/step/error events carry `sessionID`; `--session` may create when absent so it is not an authorization primitive; autostart can discover an existing server, so explicit standalone is mandatory. Reuse the public [LoreLibrary one-shot process pattern](https://github.com/Stellatopia/lore-library/blob/91c461ed7a55c6d6659279bcc03f542318b5069e/lore_library/knowledge/opencode.py) for whitelisted environment, monotonic timeout and cleanup shape only; it targets a different harness version and no V1 flag or V2 security claim is carried over.

## Native feasibility status (actual, on the assigned node)

| Lane | Status | Evidence |
| --- | --- | --- |
| Pinned OpenCode V2.5.0 executable, version, digest | **NOT TESTED** | No `opencode` binary on the node (`~/.cache/opencode/bin/` is empty). Acquiring it needs registry or release egress, which the node cannot reach. No global install attempted. |
| Containment facility (rootless podman, pinned digest) | **PASS (facility only)** | `podman 4.9.3`/`crun`, `Rootless: true`, image pinned by digest: uid/gid `65534`, interfaces `lo` only, egress `DENIED`, DNS `FAIL`, rootfs read-only, host `$HOME` and host sentinel file not visible, `Seccomp: 2`, `NoNewPrivs: 1`, zero residual containers. A pre-existing unrelated exited container was left untouched. |
| A1 standalone lease, effective config, ambient discovery negative controls | **NOT TESTED** | Requires the native executable. |
| A2 deterministic loopback synthetic provider, two isolated sessions, failure/unknown model, tool denial | **NOT TESTED** | Requires the native executable. |
| A3 timeout/cancel/cleanup, bounded output, descendants | **NOT TESTED** | Requires the native executable. |

The containment facility is sufficient; the single remaining A1 blocker is obtaining the pinned binary through an authorized artifact path. No uncontained run was attempted.

## Framework reuse and trade-offs

A general runtime abstraction (multi-harness, provider framework, event system) is rejected for this slice: it would widen the trust boundary before any single native path is verified. Standalone CLI is preferred over the private native API because its lifecycle and lease are inspectable in source; if actual captures cannot prove terminal outcome or cleanup, the private API is compared on evidence rather than assumed. Treating exit code as success is rejected because cancellation paths and forced kill both produce exit codes without a clean terminal outcome.

## Security and privacy

Default-deny, no-tool, read-only model run only. Synthetic sentinel data only; no real secret is read by any test. No prompt on argv, no `shell=True`, no ambient environment or credentials, no arbitrary caller-supplied path, endpoint, executable or credentials. Native stderr is never surfaced raw. Independent observation (filesystem, network, process/listener sentinels) rather than model refusal text establishes that a forbidden effect did not occur.

## Observability and verification

RunResult is the only record; there is no store, log or telemetry emission in this slice. Verification has two lanes: component (pure, literal oracles, scripted `execute`) and native (real pinned harness inside containment). Real native checks are never replaced by the fake process. See [test design](../../specs/runtime-foundation/test-design.md).
