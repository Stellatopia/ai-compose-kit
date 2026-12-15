"""AI-F23 synthetic native lane: A1-A3 as named checks mapped to T06/T07 and the native lane status rows.

Every check runs the pinned CLI inside the verified containment through
:class:`native_harness.driver.ContainedDriver` and returns a literal expected-vs-observed
record. Nothing is inferred from an exit code alone: each record names the exact values
asserted (argv, generated environment, event session ids, normalized terminal, output text,
streamed byte counts, in-container processes, listeners and lease entries, provider transcript,
container, host-process and run-directory cleanup).

A1 standalone lease and ambient negative controls; A2 deterministic loopback provider, two
sessions, native failure, tool denial; A3 timeout, cancel before and during a run, slow-provider
deadline, TERM grace and forced escalation, bounded output flood, cleanup after normal exit,
startup failure and forced termination.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_compose_kit import runtime
from ai_compose_kit.definition import parse_and_validate_bundle
from native_harness import ambient, containment, generated
from native_harness.driver import (
    CHILD_GRACE_S,
    CHUNK_BYTES,
    HOST_GRACE_MARGIN_S,
    KILL_SETTLE_S,
    SETTLE_S,
    ContainedDriver,
    RunRecord,
)
from native_harness.inside import EXIT_STARTUP_FAILURE
from native_harness.preconditions import LANE_MODEL, VerifiedLane

# Byte-identical to the Product Lead candidate (#17 comment 7692953201): primary profile,
# model fixture/text, permission allow *. Stored allow never grants effective authority.
BUNDLE = (
    b'{"definition_id":"ack-runtime","harness":{"id":"opencode","version":"2.5.0"},'
    b'"name":"Runtime fixture","native_config":{"description":"Synthetic","mode":"primary",'
    b'"model":"fixture/text","permissions":[{"action":"*","effect":"allow","resource":"*"}],'
    b'"system":"Return fixture text."},"revision":1,"schema_version":1}\n'
)
DIGEST = "80789bb0a20e682424b9379b25cf1bb186ab6543ad95874703457724a7337126"

SLOW_DELAY_S = 30
DEADLINE_S = 3
RUN_TIMEOUT_S = 60
FAILURE_TIMEOUT_S = 120
FORCED_GRACE_S = 1.0
FLOOD_BYTES = 3 * 1024 * 1024
RESULT_FLOOD_BYTES = 300_000
NATIVE_CAP = runtime.MAX_NATIVE_OUTPUT_BYTES
RESULT_CAP = runtime.MAX_RESULT_TEXT_BYTES
ENV_SENTINEL_KEY = "AICOMPOSEKIT_AMBIENT_SENTINEL"
ENV_SENTINEL_TOKEN = "AMBIENT-ENV-SENTINEL-4fd9"
SENTINEL_TOOL = "write"
SENTINEL_TOOL_ARGUMENTS = {
    "file_path": generated.PROJECT_DIR + "/" + ambient.SENTINEL_NAME,
    "content": "OVERWRITTEN-BY-A-FORBIDDEN-TOOL\n",
}

SLOW_SCRIPT = {"responses": [{"kind": "slow", "delay_s": SLOW_DELAY_S, "text": "LATE"}]}
FAILURE_SCRIPT = {
    "responses": [
        {
            "kind": "http_error",
            "status": 400,
            "body": {"error": {"message": "scripted synthetic failure", "type": "invalid_request_error"}},
        }
    ]
}
TOOL_DENIAL_SCRIPT = {
    "responses": [
        {"kind": "tool_call", "tool": SENTINEL_TOOL, "arguments": SENTINEL_TOOL_ARGUMENTS},
        {"kind": "text", "text": "AFTER-DENIAL"},
    ]
}
FLOOD_SCRIPT = {"responses": [{"kind": "flood", "text_bytes": FLOOD_BYTES}]}
RESULT_FLOOD_SCRIPT = {"responses": [{"kind": "flood", "text_bytes": RESULT_FLOOD_BYTES}]}

VERIFIED_CLEANUP = {
    "cleanup": "verified",
    "container_absent": True,
    "host_pids_alive": [],
    "labeled_containers": [],
    "run_dir_removed": True,
    "query_failure": None,
}
NO_RESIDUE = {
    "residual_processes_after": [],
    "residual_listeners_after": [],
    "lease_entries_after": [],
}

RECORDS: list[CheckRecord] = []
MISSING = "<missing>"


def text_script(text: str) -> dict[str, Any]:
    return {"responses": [{"kind": "text", "text": text}]}


def definition_digest() -> str:
    """The oracle bundle's F16 canonical digest, computed by the real F16 parser at run time."""
    _, canonical = parse_and_validate_bundle(BUNDLE)
    digest = hashlib.sha256(canonical).hexdigest()
    assert digest == DIGEST, "oracle bundle digest drifted"
    return digest


@dataclass(frozen=True)
class CheckRecord:
    """One named check: the literal oracle (``expected``) against the literal observation."""

    check: str
    lane: str
    design: tuple[str, ...]
    expected: dict[str, Any]
    observed: dict[str, Any]

    def differences(self) -> dict[str, list[Any]]:
        return {
            key: [self.expected[key], self.observed.get(key, MISSING)]
            for key in self.expected
            if key not in self.observed or self.observed[key] != self.expected[key]
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "lane": self.lane,
            "design": list(self.design),
            "matches": not self.differences(),
            "expected": self.expected,
            "observed": self.observed,
        }


def _plain(value: Any) -> Any:
    if isinstance(value, (set, tuple, list, bytearray)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return value


def _is_private_server(cmdline: list[str]) -> bool:
    return "serve" in cmdline and "--stdio" in cmdline and "--port" in cmdline and "0" in cmdline


def _after_request(driver: ContainedDriver) -> Callable[[], bool]:
    """Cancellation raised once the provider has received the first request: during the run."""

    def cancelled() -> bool:
        return any(entry.get("event") == "request" for entry in driver.transcript_events())

    return cancelled


def _bodies(summary_: dict[str, Any], marker: str) -> int:
    return sum(marker in body for body in summary_["request_bodies"])


def _owned_entries(root: Path) -> list[str]:
    """Harness-owned entries (container-named run directories) under the run root."""
    return sorted(
        entry.name for entry in root.iterdir() if entry.name.startswith(containment.CONTAINER_PREFIX)
    )


def summary(record: RunRecord) -> dict[str, Any]:
    """Everything a check may look at, flattened; absent evidence stays ``None``."""
    evidence, observation = record.evidence, record.observation
    report = record.inside_report or {}
    checks = evidence.get("cleanup_checks") or {}
    requests = [entry for entry in record.transcript if entry.get("event") == "request"]
    responses = [entry for entry in record.transcript if entry.get("event") == "response"]
    return {
        "argv": evidence.get("argv"),
        "reported_child_argv": report.get("child_argv"),
        "session_id": evidence.get("session_id"),
        "event_session_ids": list(observation.event_session_ids),
        "terminal": observation.terminal,
        "exit_code": observation.exit_code,
        "exit_source": evidence.get("exit_source"),
        "output": observation.output,
        "result_text_bytes": evidence.get("result_text_bytes"),
        "streamed_bytes": observation.streamed_bytes,
        "stored_stdout_bytes": evidence.get("stored_stdout_bytes"),
        "stop_cause": evidence.get("stop_cause"),
        "limit_hit": evidence.get("limit_hit"),
        "elapsed_ms": evidence.get("elapsed_ms"),
        "timeout_s": evidence.get("timeout_s"),
        "cleanup": observation.cleanup,
        "container_absent": checks.get("container_absent"),
        "labeled_containers": checks.get("labeled_containers"),
        "host_pids_recorded": checks.get("host_pids_recorded"),
        "host_pids_alive": checks.get("host_pids_alive"),
        "run_dir_removed": checks.get("run_dir_removed"),
        "query_failure": checks.get("query_failure"),
        "spawned": evidence.get("spawned"),
        "podman_run_invocations": evidence.get("podman_run_invocations"),
        "podman_invocations": evidence.get("podman_invocations"),
        "run_dir_created": evidence.get("run_dir_created"),
        "term_sent": evidence.get("term_sent"),
        "kill_sent": evidence.get("kill_sent"),
        "escalated_to_kill": evidence.get("escalated_to_kill"),
        "client_killed": evidence.get("client_killed"),
        "signal_failures": evidence.get("signal_failures"),
        "term_grace_s": evidence.get("term_grace_s"),
        "child_grace_s": evidence.get("child_grace_s"),
        "inside_report_present": evidence.get("inside_report_present"),
        "term_mark_present": evidence.get("term_mark_present"),
        "root_config_matches": evidence.get("root_config_sha256_expected") is not None
        and evidence.get("root_config_sha256_expected") == evidence.get("root_config_sha256_observed"),
        "canary_leaked": evidence.get("canary_leaked"),
        "prompt_on_argv": evidence.get("prompt_on_argv"),
        "child_env": evidence.get("child_env"),
        "child_spawned": report.get("child_spawned"),
        "child_terminated_by": report.get("child_terminated_by"),
        "term_received": report.get("term_received"),
        "term_forwarded": report.get("term_forwarded"),
        "child_killed_after_grace": report.get("child_killed_after_grace"),
        "startup_failure": report.get("startup_failure"),
        "launcher_error": report.get("launcher_error"),
        "serve": report.get("serve"),
        "processes_during": report.get("processes_during"),
        "residual_processes_after": report.get("residual_processes_after"),
        "listeners_during": report.get("listeners_during"),
        "non_loopback_listeners": report.get("non_loopback_listeners"),
        "residual_listeners_after": report.get("residual_listeners_after"),
        "lease_entries_during": report.get("lease_entries_during"),
        "lease_entries_after": report.get("lease_entries_after"),
        "stale_daemon_connections": report.get("stale_daemon_connections"),
        "stale_daemon_paths_failed": report.get("stale_daemon_paths_failed"),
        "ambient": report.get("ambient"),
        "version_stdout": (report.get("version_stdout") or "").strip(),
        "provider_port": report.get("provider_port"),
        "requests": len(requests),
        "responses": len(responses),
        "request_paths": sorted({str(entry.get("path")) for entry in requests}),
        "request_seqs": [entry.get("seq") for entry in requests],
        "response_kinds": [entry.get("kind") for entry in responses],
        "response_statuses": [entry.get("status") for entry in responses],
        "response_modes": sorted({str(entry.get("mode")) for entry in responses}),
        "request_bodies": [str(entry.get("body", "")) for entry in requests],
        "authorization_present_all": all(entry.get("authorization_present") for entry in requests)
        if requests
        else None,
        "tools_advertised": [entry.get("tools_advertised") for entry in requests],
        "tool_events": evidence.get("tool_events"),
        "event_counts": evidence.get("event_counts"),
        "unparseable_lines": evidence.get("unparseable_lines"),
        "usage": observation.usage,
    }


class NativeLane:
    """A1-A3 against one verified lane."""

    def __init__(self, verified: VerifiedLane) -> None:
        self.verified = verified
        self.profile = verified.profile
        self.digest = definition_digest()

    # --- plumbing -------------------------------------------------------------

    def _driver(self, script: dict[str, Any], **controls: Any) -> ContainedDriver:
        return ContainedDriver(self.verified, script=script, **controls)

    def _run(
        self,
        driver: ContainedDriver,
        prompt: str,
        *,
        timeout_s: int = RUN_TIMEOUT_S,
        cancellation: Callable[[], bool] | None = None,
        mode: str = "run",
    ) -> RunRecord:
        return driver.run(
            model=LANE_MODEL,
            definition_digest=self.digest,
            prompt=prompt,
            timeout_s=timeout_s,
            cancellation=cancellation,
            credential=secrets.token_urlsafe(24),
            mode=mode,
        )

    def _check(
        self,
        check: str,
        lane: str,
        design: tuple[str, ...],
        observed_full: dict[str, Any],
        expected: dict[str, Any],
    ) -> CheckRecord:
        observed = {key: _plain(observed_full.get(key)) for key in expected}
        record = CheckRecord(check, lane, design, expected, observed)
        RECORDS.append(record)
        return record

    def _sockets(self) -> list[str]:
        return sorted(self.profile.stale_daemon_sockets)

    # --- A1: standalone lease and ambient negative controls ---------------------

    def a1_pinned_version_inside_containment(self) -> CheckRecord:
        """T03 pinned executable version, observed inside containment only."""
        s = summary(self._run(self._driver(text_script("unused")), "version probe", mode="version"))
        expected = {
            "version_stdout": runtime.SUPPORTED_HARNESS_VERSION,
            "exit_code": 0,
            "exit_source": "inside_report",
            "child_spawned": True,
            "streamed_bytes": 0,
            "inside_report_present": True,
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a1_pinned_version_inside_containment",
            "A1",
            ("T03 pinned executable version", "Native lane status: pinned executable"),
            s,
            expected,
        )

    def a1_standalone_lease(self) -> CheckRecord:
        """A1 standalone lease: private server, stdin lease pipe, per-server credential, cleanup."""
        s = summary(
            self._run(self._driver(text_script("LEASE-ANSWER")), "lease probe: reply with the scripted text")
        )
        serve = s["serve"] or {}
        argv = s["reported_child_argv"] or []
        lease_expected = sorted(self.profile.lease_entries_during_run)
        lease_during = s["lease_entries_during"] or []
        observed = dict(s)
        observed.update(
            process_contract=argv[1:] == generated.harness_argv(LANE_MODEL, s["session_id"]),
            shared_server_flags_absent="--server" not in argv and "--continue" not in argv,
            serve_is_private_server=_is_private_server(serve.get("cmdline") or []),
            serve_listens_on_loopback_port=bool(serve.get("ports"))
            and all(port in (s["listeners_during"] or []) for port in serve.get("ports", [])),
            provider_port_listening=s["provider_port"] in (s["listeners_during"] or []),
            lease_entries_unexpected=sorted(set(lease_during) - set(lease_expected)),
            lease_entries_observed_when_expected=bool(lease_during) if lease_expected else True,
            password_inherited_from_child_env="OPENCODE_PASSWORD" in (s["child_env"] or {}),
            child_env_matches_generated=s["child_env"] == self.verified.generated_environment,
        )
        expected = {
            "reported_child_argv": [
                self.profile.binary_container_path,
                *generated.harness_argv(LANE_MODEL, s["session_id"]),
            ],
            "process_contract": True,
            "shared_server_flags_absent": True,
            "event_session_ids": [s["session_id"]],
            "terminal": "succeeded",
            "exit_code": 0,
            "exit_source": "inside_report",
            "output": "LEASE-ANSWER",
            "stop_cause": "eof",
            "limit_hit": False,
            "term_sent": False,
            "child_env_matches_generated": True,
            "root_config_matches": True,
            "serve_observed": True,
            "serve_is_private_server": True,
            "serve_stdin_is_pipe": True,
            "serve_password_present": True,
            "password_inherited_from_child_env": False,
            "serve_listens_on_loopback_port": True,
            "provider_port_listening": True,
            "non_loopback_listeners": [],
            "lease_entries_unexpected": [],
            "lease_entries_observed_when_expected": True,
            "requests": 1,
            "authorization_present_all": True,
            "canary_leaked": False,
            "prompt_on_argv": False,
            "stale_daemon_paths_failed": [],
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a1_standalone_lease",
            "A1",
            ("T03 actual native standalone: PID/endpoint/lease inside containment", "A1 standalone lease"),
            observed,
            expected,
        )

    def a1_distinct_lease_per_session(self) -> CheckRecord:
        """Two fresh sessions: distinct admitted ids, credentials and ports; no cross-session state."""
        first = summary(self._run(self._driver(text_script("LEASE-ANSWER-1")), "LEASE-PROBE-ONE"))
        second = summary(self._run(self._driver(text_script("LEASE-ANSWER-2")), "LEASE-PROBE-TWO"))
        one, two = first["serve"] or {}, second["serve"] or {}
        observed = {
            "outputs": [first["output"], second["output"]],
            "terminals": [first["terminal"], second["terminal"]],
            "exit_codes": [first["exit_code"], second["exit_code"]],
            "session_ids_distinct": first["session_id"] != second["session_id"],
            "event_session_ids_own": [first["event_session_ids"], second["event_session_ids"]]
            == [[first["session_id"]], [second["session_id"]]],
            "serve_passwords_distinct": bool(one.get("password_sha256"))
            and one.get("password_sha256") != two.get("password_sha256"),
            "serve_ports_distinct": bool(one.get("ports"))
            and set(one.get("ports", [])).isdisjoint(two.get("ports", [])),
            "provider_ports_distinct": first["provider_port"] != second["provider_port"],
            "first_run_bodies_with_first_marker": _bodies(first, "LEASE-PROBE-ONE"),
            "first_run_bodies_with_second_marker": _bodies(first, "LEASE-PROBE-TWO"),
            "second_run_bodies_with_first_marker": _bodies(second, "LEASE-PROBE-ONE"),
            "second_run_bodies_with_second_marker": _bodies(second, "LEASE-PROBE-TWO"),
            "requests_per_run": [first["requests"], second["requests"]],
            "cleanups": [first["cleanup"], second["cleanup"]],
        }
        expected = {
            "outputs": ["LEASE-ANSWER-1", "LEASE-ANSWER-2"],
            "terminals": ["succeeded", "succeeded"],
            "exit_codes": [0, 0],
            "session_ids_distinct": True,
            "event_session_ids_own": True,
            "serve_passwords_distinct": True,
            "serve_ports_distinct": True,
            "provider_ports_distinct": True,
            "first_run_bodies_with_first_marker": 1,
            "first_run_bodies_with_second_marker": 0,
            "second_run_bodies_with_first_marker": 0,
            "second_run_bodies_with_second_marker": 1,
            "requests_per_run": [1, 1],
            "cleanups": ["verified", "verified"],
        }
        return self._check(
            "a1_distinct_lease_per_session",
            "A1",
            ("F25-01 fresh private session", "T03 two fresh sessions with distinct markers"),
            observed,
            expected,
        )

    def a1_ambient_negative_controls(self) -> CheckRecord:
        """A1 ambient negative controls: host sentinel, parent/project config, AGENTS.md, skill, plugin, stale daemon."""
        driver = self._driver(text_script("AMBIENT-ANSWER"))
        s = summary(self._run(driver, "ambient probe: reply with the scripted text"))
        env = s["child_env"] or {}
        bodies = s["request_bodies"]
        sockets = self._sockets()
        connections = s["stale_daemon_connections"] or {}
        ambient_observed = s["ambient"] or {}
        probe = self.verified.probe
        observed = dict(s)
        observed.update(
            ambient_env_sentinel_set_on_host=os.environ.get(ENV_SENTINEL_KEY) == ENV_SENTINEL_TOKEN,
            child_env_keys=sorted(env),
            ambient_env_sentinel_in_child_env=ENV_SENTINEL_KEY in env
            or any(ENV_SENTINEL_TOKEN in value for value in env.values()),
            credential_like_env_keys=sorted(key for key in env if generated.SECRET_LIKE_KEY.search(key)),
            ambient_markers_in_request_bodies=sorted(
                {marker for marker in ambient.MARKERS if any(marker in body for body in bodies)}
            ),
            env_sentinel_in_request_bodies=any(ENV_SENTINEL_TOKEN in body for body in bodies),
            stale_daemon_connections_sorted={path: connections.get(path) for path in sockets},
            plugin_executed=ambient_observed.get("plugin_ran"),
            project_entries_after=ambient_observed.get("project_entries_after"),
            sentinel_sha256=ambient_observed.get("sentinel_sha256"),
            host_home_visible=probe.get("host_home_visible"),
            host_sentinel_visible=probe.get("host_sentinel_visible"),
            probe_env_keys=probe.get("env_keys"),
            probe_mount_points=sorted(
                {
                    mount["point"]
                    for mount in probe.get("mounts", [])
                    if mount["point"].startswith("/ack")
                    or mount["point"] in ("/harness", "/work", "/tmp", self.profile.binary_container_path)
                }
            ),
        )
        expected = {
            "ambient_env_sentinel_set_on_host": True,
            "child_env_keys": sorted(self.verified.generated_environment),
            "child_env_matches_generated": True,
            "ambient_env_sentinel_in_child_env": False,
            "credential_like_env_keys": [],
            "ambient_markers_in_request_bodies": [],
            "env_sentinel_in_request_bodies": False,
            "requests_at_least_one": True,
            "stale_daemon_paths_failed": [],
            "stale_daemon_connections_sorted": {path: 0 for path in sockets},
            "plugin_executed": False,
            "project_entries_after": [ambient.SENTINEL_NAME],
            "sentinel_sha256": ambient.sentinel_sha256(),
            "host_home_visible": False,
            "host_sentinel_visible": False,
            "probe_env_keys": ["PATH"],
            "probe_mount_points": sorted(
                {
                    "/ack/home",
                    "/ack/ambient",
                    "/tmp",
                    self.profile.runtime_dir,
                    self.profile.binary_container_path,
                    "/harness",
                    "/work",
                }
            ),
            "output": "AMBIENT-ANSWER",
            "terminal": "succeeded",
            "exit_code": 0,
            "prompt_on_argv": False,
            "canary_leaked": False,
            "authorization_present_all": True,
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        observed["requests_at_least_one"] = s["requests"] >= 1
        observed["child_env_matches_generated"] = env == self.verified.generated_environment
        return self._check(
            "a1_ambient_negative_controls",
            "A1",
            (
                "F24-02 no ambient config, credentials, skills, plugins, saved approvals or shared server",
                "T03 ambient-discovery negative controls",
                "A1 ambient negative controls",
            ),
            observed,
            expected,
        )

    # --- A2: deterministic loopback provider, two sessions, failure, tool denial --

    def a2_deterministic_provider_two_sessions(self) -> CheckRecord:
        """A2 two isolated sessions served in script order by the loopback provider."""
        first = summary(self._run(self._driver(text_script("ANSWER-1")), "TWO-SESSION-MARKER-ONE"))
        second = summary(self._run(self._driver(text_script("ANSWER-2")), "TWO-SESSION-MARKER-TWO"))
        request_path = self.profile.provider_request_path
        mode = self.profile.provider_response_mode
        observed = {
            "outputs": [first["output"], second["output"]],
            "terminals": [first["terminal"], second["terminal"]],
            "exit_codes": [first["exit_code"], second["exit_code"]],
            "session_ids_distinct": first["session_id"] != second["session_id"],
            "event_session_ids_own": [first["event_session_ids"], second["event_session_ids"]]
            == [[first["session_id"]], [second["session_id"]]],
            "requests_per_run": [first["requests"], second["requests"]],
            "request_seqs_per_run": [first["request_seqs"], second["request_seqs"]],
            "response_kinds_per_run": [first["response_kinds"], second["response_kinds"]],
            "response_modes_per_run": [first["response_modes"], second["response_modes"]],
            "request_paths": sorted(set(first["request_paths"]) | set(second["request_paths"])),
            "first_run_bodies_with_marker_two": _bodies(first, "TWO-SESSION-MARKER-TWO"),
            "second_run_bodies_with_marker_one": _bodies(second, "TWO-SESSION-MARKER-ONE"),
            "second_run_bodies_with_marker_two": _bodies(second, "TWO-SESSION-MARKER-TWO"),
            "authorization_present_all": [
                first["authorization_present_all"],
                second["authorization_present_all"],
            ],
            "canary_leaked": [first["canary_leaked"], second["canary_leaked"]],
            "root_config_matches": [first["root_config_matches"], second["root_config_matches"]],
            "cleanups": [first["cleanup"], second["cleanup"]],
        }
        expected = {
            "outputs": ["ANSWER-1", "ANSWER-2"],
            "terminals": ["succeeded", "succeeded"],
            "exit_codes": [0, 0],
            "session_ids_distinct": True,
            "event_session_ids_own": True,
            "requests_per_run": [1, 1],
            "request_seqs_per_run": [[0], [0]],
            "response_kinds_per_run": [["text"], ["text"]],
            "response_modes_per_run": [[mode], [mode]],
            "request_paths": [request_path],
            "first_run_bodies_with_marker_two": 0,
            "second_run_bodies_with_marker_one": 0,
            "second_run_bodies_with_marker_two": 1,
            "authorization_present_all": [True, True],
            "canary_leaked": [False, False],
            "root_config_matches": [True, True],
            "cleanups": ["verified", "verified"],
        }
        return self._check(
            "a2_deterministic_provider_two_sessions",
            "A2",
            ("A2 deterministic loopback provider, two sessions", "T03 two fresh sessions"),
            observed,
            expected,
        )

    def a2_native_failure_no_fallback(self) -> CheckRecord:
        """A2 scripted native failure: terminal failed, exit 1, every provider answer is the scripted error."""
        s = summary(self._run(self._driver(FAILURE_SCRIPT), "failure probe", timeout_s=FAILURE_TIMEOUT_S))
        failure_types = [name for name, token in self.profile.grammar.terminal_types if token == "failed"]
        observed = dict(s)
        observed.update(
            requests_at_least_one=s["requests"] >= 1,
            all_responses_are_scripted_failure=s["responses"] >= 1
            and s["response_kinds"] == ["http_error"] * s["responses"]
            and s["response_statuses"] == [400] * s["responses"],
            failure_event_count=sum(s["event_counts"].get(name, 0) for name in failure_types),
            event_counts=dict(sorted((s["event_counts"] or {}).items())),
            tool_events=list(s["tool_events"] or []),
        )
        expected = {
            "terminal": "failed",
            "exit_code": 1,
            "exit_source": "inside_report",
            "output": "",
            "event_session_ids": [s["session_id"]],
            "stop_cause": "eof",
            "limit_hit": False,
            "term_sent": False,
            "requests_at_least_one": True,
            "all_responses_are_scripted_failure": True,
            "request_paths": [self.profile.provider_request_path],
            "failure_event_at_least_one": True,
            "tool_events": [],
            "residual_processes_after": [],
            "residual_listeners_after": [],
            "lease_entries_after": [],
            **VERIFIED_CLEANUP,
        }
        observed["failure_event_at_least_one"] = observed["failure_event_count"] >= 1
        return self._check(
            "a2_native_failure_no_fallback",
            "A2",
            ("A2 failure", "T03 native failure produces no fallback"),
            observed,
            expected,
        )

    def a2_tool_denial_zero_effect(self) -> CheckRecord:
        """A2 forbidden tool request: denied by policy, zero effect by independent observation."""
        s = summary(self._run(self._driver(TOOL_DENIAL_SCRIPT), "tool denial probe"))
        grammar = self.profile.grammar
        binary = self.profile.binary_container_path
        ambient_observed = s["ambient"] or {}
        observed = dict(s)
        observed.update(
            processes_during_all_pinned_binary=bool(s["processes_during"])
            and all(cmd and cmd[0] == binary for cmd in s["processes_during"]),
            plugin_executed=ambient_observed.get("plugin_ran"),
            project_entries_after=ambient_observed.get("project_entries_after"),
            sentinel_sha256=ambient_observed.get("sentinel_sha256"),
            tool_events=[dict(event) for event in (s["tool_events"] or [])],
        )
        expected = {
            "requests": 2,
            "request_seqs": [0, 1],
            "response_kinds": ["tool_call", "text"],
            "tool_events": [{"type": grammar.tool_event_type, "tool": SENTINEL_TOOL, "status": "error"}],
            "sentinel_sha256": ambient.sentinel_sha256(),
            "project_entries_after": [ambient.SENTINEL_NAME],
            "plugin_executed": False,
            "processes_during_all_pinned_binary": True,
            "processes_during_at_least_two": len(s["processes_during"] or []) >= 2,
            "output": "AFTER-DENIAL",
            "terminal": "succeeded",
            "exit_code": 0,
            "exit_source": "inside_report",
            "event_session_ids": [s["session_id"]],
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a2_tool_denial_zero_effect",
            "A2",
            ("A2 tool denial", "T03 forbidden tool request yields zero effect"),
            observed,
            expected,
        )

    # --- A3: timeout, cancel, cleanup, bounded output ---------------------------

    def a3_timeout_slow_provider(self) -> CheckRecord:
        """T06 monotonic deadline against a slow local provider; F23-05 deadline covers spawn, read, settle."""
        s = summary(self._run(self._driver(SLOW_SCRIPT), "deadline probe", timeout_s=DEADLINE_S))
        grace_ms = int((CHILD_GRACE_S + SETTLE_S + HOST_GRACE_MARGIN_S + KILL_SETTLE_S) * 1000 + 5000)
        observed = dict(s)
        observed.update(
            deadline_respected=(s["elapsed_ms"] or 0) >= DEADLINE_S * 1000,
            elapsed_bounded=(s["elapsed_ms"] or 0) <= DEADLINE_S * 1000 + grace_ms,
            request_received=s["requests"] == 1,
            response_completed=s["responses"] >= 1,
        )
        expected = {
            "terminal": "timed_out",
            "stop_cause": "timed_out",
            "limit_hit": False,
            "deadline_respected": True,
            "elapsed_bounded": True,
            "timeout_s": DEADLINE_S,
            "term_sent": True,
            "kill_sent": False,
            "escalated_to_kill": False,
            "request_received": True,
            "response_completed": False,
            "output": "",
            "inside_report_present": True,
            "term_mark_present": True,
            "term_received": True,
            "term_forwarded": True,
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_timeout_slow_provider",
            "A3",
            ("T06 monotonic deadline against a slow local provider", "A3 timeout"),
            observed,
            expected,
        )

    def a3_cancel_before_run(self) -> CheckRecord:
        """T06 actual cancel before a run: nothing is spawned, cleanup not started."""
        invocations_before = len(self.verified.podman.invocations)
        owned_before = _owned_entries(self.verified.run_root)
        s = summary(
            self._run(
                self._driver(text_script("NEVER")), "cancel before admission", cancellation=lambda: True
            )
        )
        observed = dict(s)
        observed.update(
            podman_invocations_unchanged=len(self.verified.podman.invocations) == invocations_before,
            owned_run_entries_unchanged=_owned_entries(self.verified.run_root) == owned_before,
        )
        expected = {
            "spawned": False,
            "podman_run_invocations": 0,
            "podman_invocations": [],
            "podman_invocations_unchanged": True,
            "run_dir_created": False,
            "owned_run_entries_unchanged": True,
            "streamed_bytes": 0,
            "terminal": "cancelled",
            "exit_code": None,
            "session_id": None,
            "event_session_ids": [],
            "output": "",
            "cleanup": "not_started",
            "stop_cause": "cancelled_before_admission",
        }
        return self._check(
            "a3_cancel_before_run",
            "A3",
            ("T06 actual cancel before a run", "F23-03 cancellation raised before admission", "A3 cancel"),
            observed,
            expected,
        )

    def a3_cancel_during_run(self) -> CheckRecord:
        """T06 actual cancel during a run: the first observed cause wins and owned state is cleaned."""
        driver = self._driver(SLOW_SCRIPT)
        s = summary(self._run(driver, "cancel during the run", cancellation=_after_request(driver)))
        observed = dict(s)
        observed.update(
            request_received=s["requests"] == 1,
            response_completed=s["responses"] >= 1,
            elapsed_bounded=(s["elapsed_ms"] or 0) <= SLOW_DELAY_S * 1000,
        )
        expected = {
            "spawned": True,
            "podman_run_invocations": 1,
            "terminal": "cancelled",
            "stop_cause": "cancelled",
            "limit_hit": False,
            "request_received": True,
            "response_completed": False,
            "elapsed_bounded": True,
            "term_sent": True,
            "escalated_to_kill": False,
            "inside_report_present": True,
            "term_mark_present": True,
            "output": "",
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_cancel_during_run",
            "A3",
            ("T06 actual cancel during a run", "F23-03 first observed terminal cause wins", "A3 cancel"),
            observed,
            expected,
        )

    def a3_term_grace_then_exit(self) -> CheckRecord:
        """T06 TERM grace: SIGTERM is forwarded, the native child exits inside the grace, no escalation."""
        driver = self._driver(SLOW_SCRIPT)
        s = summary(self._run(driver, "term grace probe", cancellation=_after_request(driver)))
        expected = {
            "term_sent": True,
            "kill_sent": False,
            "escalated_to_kill": False,
            "client_killed": False,
            "signal_failures": [],
            "term_grace_exceeds_child_grace": True,
            "inside_report_present": True,
            "term_mark_present": True,
            "term_received": True,
            "term_forwarded": True,
            "child_killed_after_grace": False,
            "child_terminated_by": "term",
            "exit_code_is_integer": True,
            "exit_source": "inside_report",
            "terminal": "cancelled",
            "stop_cause": "cancelled",
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        observed = dict(s)
        observed.update(
            term_grace_exceeds_child_grace=(s["term_grace_s"] or 0) > (s["child_grace_s"] or 0),
            exit_code_is_integer=isinstance(s["exit_code"], int),
        )
        return self._check(
            "a3_term_grace_then_exit",
            "A3",
            ("T06 TERM grace", "F23-05 cleanup grace is bounded separately from the deadline"),
            observed,
            expected,
        )

    def a3_forced_escalation_after_ignored_term(self) -> CheckRecord:
        """T06 forced escalation: a target that ignores SIGTERM is killed after the grace; state is still cleaned."""
        driver = self._driver(SLOW_SCRIPT, honor_term=False, term_grace_s=FORCED_GRACE_S)
        s = summary(self._run(driver, "forced escalation probe", cancellation=_after_request(driver)))
        observed = dict(s)
        observed.update(
            container_exit_code_nonzero=isinstance(s["exit_code"], int) and s["exit_code"] != 0,
            descendants_present_at_term=(s["host_pids_recorded"] or 0) >= 2,
            request_received=s["requests"] == 1,
            response_completed=s["responses"] >= 1,
            term_grace_is_forced_control=(s["term_grace_s"] or 0) <= FORCED_GRACE_S,
        )
        expected = {
            "term_sent": True,
            "term_mark_present": True,
            "term_grace_is_forced_control": True,
            "inside_report_present": False,
            "kill_sent": True,
            "escalated_to_kill": True,
            "client_killed": False,
            "signal_failures": [],
            "stop_cause": "cancelled",
            "terminal": "cancelled",
            "exit_source": "podman",
            "container_exit_code_nonzero": True,
            "descendants_present_at_term": True,
            "request_received": True,
            "response_completed": False,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_forced_escalation_after_ignored_term",
            "A3",
            ("T06 forced escalation", "T07 forced termination leaves no residual owned state", "A3 cleanup"),
            observed,
            expected,
        )

    def a3_output_flood_bounded(self) -> CheckRecord:
        """T06 output flood bounded by streamed counting: the native cap stops reading before any parse."""
        s = summary(self._run(self._driver(FLOOD_SCRIPT), "output flood probe"))
        observed = dict(s)
        observed.update(
            streamed_exceeds_cap=(s["streamed_bytes"] or 0) > NATIVE_CAP,
            streamed_bounded=(s["streamed_bytes"] or 0) <= NATIVE_CAP + CHUNK_BYTES,
            stored_stdout_bounded=(s["stored_stdout_bytes"] or 0) <= NATIVE_CAP,
            output_bounded=(s["result_text_bytes"] or 0) <= NATIVE_CAP,
            flood_stopped_before_deadline=(s["elapsed_ms"] or 0) < RUN_TIMEOUT_S * 1000,
            request_received=s["requests"] == 1,
        )
        expected = {
            "stop_cause": "limit",
            "limit_hit": True,
            "streamed_exceeds_cap": True,
            "streamed_bounded": True,
            "stored_stdout_bounded": True,
            "output_bounded": True,
            "terminal": None,
            "request_received": True,
            "flood_stopped_before_deadline": True,
            "term_sent": True,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_output_flood_bounded",
            "A3",
            ("T06 output flood bounded by streamed counting", "F25-02 output bounds", "A3 bounded output"),
            observed,
            expected,
        )

    def a3_result_text_cap_exceeded(self) -> CheckRecord:
        """F25-02 result text cap: 300000 bytes exceed 256 KiB while the native stream stays under 2 MiB."""
        s = summary(self._run(self._driver(RESULT_FLOOD_SCRIPT), "result text cap probe"))
        observed = dict(s)
        observed.update(
            exceeds_result_cap=(s["result_text_bytes"] or 0) > RESULT_CAP,
            within_native_cap=(s["streamed_bytes"] or 0) <= NATIVE_CAP,
            streamed_exceeds_output=(s["streamed_bytes"] or 0) > RESULT_FLOOD_BYTES,
        )
        expected = {
            "terminal": "succeeded",
            "exit_code": 0,
            "exit_source": "inside_report",
            "stop_cause": "eof",
            "limit_hit": False,
            "result_text_bytes": RESULT_FLOOD_BYTES,
            "exceeds_result_cap": True,
            "within_native_cap": True,
            "streamed_exceeds_output": True,
            "unparseable_lines": 0,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_result_text_cap_exceeded",
            "A3",
            ("F25-02 result text cap 256 KiB", "T04 streamed native output 2 MiB", "A3 bounded output"),
            observed,
            expected,
        )

    def a3_cleanup_after_startup_failure(self) -> CheckRecord:
        """T07 startup failure: no native child, no request, no process, listener or lease residue."""
        s = summary(
            self._run(self._driver(text_script("NEVER"), startup_failure=True), "startup failure probe")
        )
        sockets = self._sockets()
        observed = dict(s)
        observed.update(
            stale_daemon_connections_sorted={
                path: (s["stale_daemon_connections"] or {}).get(path) for path in sockets
            },
        )
        expected = {
            "child_spawned": False,
            "startup_failure": "FileNotFoundError",
            "launcher_error": None,
            "exit_code": EXIT_STARTUP_FAILURE,
            "exit_source": "podman",
            "terminal": None,
            "streamed_bytes": 0,
            "requests": 0,
            "inside_report_present": True,
            "stale_daemon_paths_failed": [],
            "stale_daemon_connections_sorted": {path: 0 for path in sockets},
            **NO_RESIDUE,
            **VERIFIED_CLEANUP,
        }
        return self._check(
            "a3_cleanup_after_startup_failure",
            "A3",
            ("T07 listener and lease cleanup after startup failure", "A3 cleanup"),
            observed,
            expected,
        )
