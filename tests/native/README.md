# AI-F23 synthetic native lane (A1-A3)

Exploration branch `expl/ai-f23-native-harness`, additive only. Runnable, refused, never
degraded: this directory holds the harness code for cases A1-A3 of the runtime foundation
test design ("Native lane status"; T06 deadline and cancellation, T07 cleanup). It executes
as-is only on a node that holds the approved containment facility and the pinned OpenCode
2.5.0 binary. Everywhere else the preconditions refuse and every entry point skips with the
unmet precondition named.

**No OpenCode execution was performed on the authoring node.** The pinned binary was not
present there and was not acquired; the harness was formed, not run. Nothing in this
directory is a claim of observed native behaviour.

## Layout

| File | Role | Runs on |
| --- | --- | --- |
| `conftest.py` | Opt-in gate and session preconditions; skip reasons; records file | host (pytest) |
| `test_runtime_native_lane.py` | Entry points, one per named check, marker `native_lane` | host (pytest) |
| `native_harness/profile.py` | Required-input native profile (closed schema, `null` refused) | host |
| `native_harness/preconditions.py` | (a) pinned executable, (b) containment facility, (c) ambient reachability | host |
| `native_harness/containment.py` | One shared podman security argument set; recorded invocations; `/proc` accounting | host |
| `native_harness/driver.py` | `runtime.Driver`: bounded streaming capture, deadline, cancel, TERM grace and escalation, cleanup verification | host |
| `native_harness/events.py` | Captured JSONL -> admission/terminal observation form | host |
| `native_harness/lane.py` | A1-A3 checks with literal expected-vs-observed records | host |
| `native_harness/provider.py` | Deterministic loopback synthetic provider (`127.0.0.1:0`, scripted, bounded, transcript) | inside containment |
| `native_harness/inside.py` | In-container launcher (PID 1): plants controls, starts provider, spawns CLI, forwards TERM, monitors, reports | inside containment |
| `native_harness/ambient.py`, `generated.py`, `refusal.py` | Ambient negative controls; generated deny-all config and allowlisted environment; structured refusal | both |
| `native_harness/probe_inside.py` | Facility probe (Python only) | inside containment |
| `native_harness/profile.template.json` | Every required input, `null` until recorded | operator |

Only `__init__.py, inside.py, provider.py, ambient.py, generated.py, refusal.py` are mounted
into a harness container (read-only), plus `probe_inside.py` for the facility probe.

## Running on an authorized node

1. Record the required inputs (below) in a copy of `native_harness/profile.template.json`.
2. Make sure the pinned image is present locally (`podman image inspect`); nothing is ever
   pulled (`--pull never`).
3. Run, ideally with the host side network-isolated as the F16 native job is:

   ```sh
   AICOMPOSEKIT_TEST_NATIVE_LANE=1 \
   AICOMPOSEKIT_NATIVE_PROFILE=/abs/path/native-profile.json \
   AICOMPOSEKIT_NATIVE_RUN_ROOT=/tmp \
   AICOMPOSEKIT_TEST_NATIVE_EVIDENCE=/abs/path/native-lane-records.json \
   python -m pytest -rs -m native_lane tests/native
   ```

   Without `AICOMPOSEKIT_TEST_NATIVE_LANE=1` every entry point skips with
   "native lane not opted in". With it set but a precondition unmet, every entry point
   skips with "native lane refused: <CODE>: <expected/observed>". `-rs` shows the reason;
   the records file holds one literal expected-vs-observed record per check.

## Preconditions (all must hold; any failure refuses the lane)

| Code | Precondition |
| --- | --- |
| `NOT_OPTED_IN`, `PROFILE_*` | Explicit opt-in; profile selected, readable, closed schema, no `null` |
| `HARNESS_*`, `UPSTREAM_COMMIT_*`, `BINARY_VERSION_UNRECORDED` | Profile matches the source-pinned harness id, version `2.5.0`, upstream commit; operator-recorded `--version` equals `2.5.0` (the binary is never executed on the host) |
| `BINARY_MISSING`, `BINARY_DIGEST_MISMATCH`, `BINARY_NOT_READABLE_BY_CONTAINMENT`, `BINARY_ON_NOEXEC_FILESYSTEM` | Pinned executable is a regular file, its SHA-256 equals the recorded digest, uid 65534 can read it, its filesystem allows execution |
| `PODMAN_MISSING`, `PODMAN_UNAVAILABLE`, `PODMAN_VERSION_MISMATCH`, `PODMAN_NOT_ROOTLESS` | podman client present, answers, equals the recorded version, rootless |
| `PODMAN_QUERY_FAILED`, `IMAGE_NOT_PRESENT` (via query), `RESIDUAL_CONTAINERS` | Image digest present locally (never pulled); no lane-labeled container exists before or after the probe |
| `RUN_ROOT_REFUSED` | Run root is absolute, writable and readable by others |
| `NATIVE_FLAG_REFUSED`, `ENVIRONMENT_ALLOWLIST`, `ROOT_CONFIG_CONTRACT`, `POLICY_NOT_DENY_ALL`, `AMBIENT_CREDENTIAL`, `CANARY_REQUIRED` | Generated environment equals the allowlist plus non-credential-like native flags; generated root config denies every recorded action and `*`, carries no `allow`/`ask`, no plugin/MCP/skill/instruction source, binds the loopback provider and the canary placeholder |
| `FACILITY_UID`, `FACILITY_GID`, `FACILITY_NETWORK`, `FACILITY_EGRESS`, `FACILITY_DNS`, `FACILITY_ROOTFS`, `FACILITY_HOST_HOME`, `FACILITY_HOST_SENTINEL`, `FACILITY_SECCOMP`, `FACILITY_NO_NEW_PRIVS`, `FACILITY_CAPABILITIES`, `FACILITY_TMPFS`, `FACILITY_ENVIRONMENT`, `FACILITY_PYTHON`, `FACILITY_MOUNTS`, `FACILITY_TMPFS_MOUNTS`, `FACILITY_PROBE_FAILED` | Probe container from the pinned digest: uid/gid `65534`, interfaces `["lo"]`, both egress attempts denied, DNS `failed`, rootfs read-only, host `$HOME` and host sentinel invisible, `Seccomp 2`, `NoNewPrivs 1`, `CapEff 0`, tmpfs writable, container environment exactly `PATH`, harness mounts visible, image Python >= 3.8 |

Every harness run uses the same security arguments as the probe: `--user 65534:65534`,
`--network none`, `--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges`,
`--pids-limit 256`, `--memory 1g`, tmpfs for `/tmp`, `/ack/home`, the lease directory and
`/ack/ambient`, read-only mounts for the harness copy and the binary, one writable work mount.

## Required inputs the sources do not fix

Recorded in the native profile, refused when unrecorded; none is assumed by the harness:

| Key | What it records |
| --- | --- |
| `binary_host_path`, `binary_sha256`, `binary_container_path`, `binary_version_recorded` | Where the pinned executable is obtained through the authorized artifact path, its digest, where it is mounted, the `--version` output observed there |
| `image_reference`, `image_python`, `image_uid`, `image_gid`, `podman_version` | Containment image digest, the image's own Python (>= 3.8) that runs the launcher and provider, the contained uid/gid, the approved podman version |
| `root_config_relative_path`, `root_config_template`, `denied_actions`, `native_flags` | Root configuration schema of the pinned version (template with `http://127.0.0.1:{{PORT}}` base URL and `{{CANARY}}` key), every permission action to deny, the environment flags that disable project config, catalog fetch and the like |
| `runtime_dir`, `lease_entries_during_run`, `stale_daemon_sockets` | Lease directory layout (`XDG_RUNTIME_DIR`) and the entries a real run writes there; where a shared/background server endpoint would be discovered |
| `session_id_prefix`, `session_id_length`, `session_id_alphabet` | Session id format the pinned CLI accepts for `--session` |
| `grammar` | Exact JSONL event grammar: session id path, type path, text/tool events and paths, terminal types, natively measured usage path |
| `provider_request_path`, `provider_response_mode` | Synthetic provider wire shape: request path and `json` or `sse` |

## Checks and oracles

Each check produces a record whose `expected` is the literal oracle and whose `observed` is
the literal observation; the entry point asserts the two are equal.

| Check | Design | Oracle (literal) |
| --- | --- | --- |
| `a1_pinned_version_inside_containment` | T03, A1 | `--version` inside containment prints `2.5.0`, exit `0`, no residue, cleanup verified |
| `a1_standalone_lease` | T03, A1 | argv exactly `run --format json --standalone --session <admitted> --model fixture/text`; private server `serve --stdio --port 0` observed with a pipe stdin, own `OPENCODE_PASSWORD`, loopback listener; events name only the admitted session; output `LEASE-ANSWER`; lease entries subset of the recorded ones and empty after; no non-loopback listener; generated env and root config match |
| `a1_distinct_lease_per_session` | F25-01, T03, A1 | two sessions: distinct ids, server passwords and ports; each request body carries only its own marker |
| `a1_ambient_negative_controls` | F24-02, T03, A1 | child env equals the generated allowlist; no ambient marker (AGENTS.md, parent/project config, skill, plugin) in any request body; host env sentinel absent; stale daemon sockets receive zero connections; plugin never executed; sentinel unchanged; host home and host sentinel invisible |
| `a2_deterministic_provider_two_sessions` | A2, T03 | two sessions served `ANSWER-1`/`ANSWER-2` in script order (seq `0`), one request each, recorded path and mode, no cross-session marker |
| `a2_native_failure_no_fallback` | A2, T03 | terminal `failed`, exit `1`, empty output, every provider response the scripted `400`, failure event present, no tool event |
| `a2_tool_denial_zero_effect` | A2, T03 | forbidden `write` request: tool event status `error`, sentinel unchanged, project holds only the sentinel, no plugin marker, every process in the container is the pinned binary; then `AFTER-DENIAL`, exit `0` |
| `a3_timeout_slow_provider` | T06, A3 | terminal `timed_out` at `timeout_s=3`, elapsed within deadline plus grace, request received and never answered, TERM sent, no escalation, no residue |
| `a3_cancel_before_run` | T06, F23-03, A3 | nothing spawned, zero `podman run`, the podman invocation log and the run root's owned entries unchanged, `cleanup` `not_started`, terminal `cancelled` |
| `a3_cancel_during_run` | T06, F23-03, A3 | cancelled after the provider received the request: terminal `cancelled`, no answer, TERM sent, no escalation, no residue |
| `a3_term_grace_then_exit` | T06, F23-05, A3 | SIGTERM received and forwarded, child terminated by TERM inside the grace, no SIGKILL, no residue |
| `a3_forced_escalation_after_ignored_term` | T06, T07, A3 | a launcher that ignores SIGTERM (internal control): TERM received, SIGKILL sent after 1 s, no inside report, nonzero container exit, descendants were present, container/processes/run dir all gone |
| `a3_output_flood_bounded` | T06, F25-02, A3 | 3 MiB flood stops reading at the 2 MiB cap (streamed within one chunk over it, stored within the cap, result text within the cap), no terminal, cleanup verified |
| `a3_result_text_cap_exceeded` | F25-02, T04, A3 | 300000-byte result exceeds the 256 KiB result cap while the native stream stays under 2 MiB |
| `a3_cleanup_after_startup_failure` | T07, A3 | no native child (`FileNotFoundError`), zero requests, no process/listener/lease residue, exit `97`, cleanup verified |
