"""Contained native driver for the AI-F23 synthetic lane (``ai_compose_kit.runtime.Driver``).

Runs the pinned CLI only inside the verified containment: generated deny-all root
configuration, generated allowlisted environment, prompt on stdin. The host performs bounded
streaming capture of native stdout and stderr with streamed byte counting before any parse, a
monotonic deadline covering spawn, read and settle, cancellation observed before and during the
run, SIGTERM with a bounded grace then forced SIGKILL escalation, normalization into a
``DriverObservation`` (the admitted session id kept separate from event session ids) and cleanup
verification that leaves no residual owned state. A run that cannot start inside containment
fails; it is never degraded to an uncontained run. Raw native stderr is counted and hashed,
never surfaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import selectors
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_compose_kit import runtime
from native_harness import containment, events, generated, provider
from native_harness.preconditions import RUN_FILES, VerifiedLane, prepare_run_dir, write_readable
from native_harness.refusal import PreconditionFailure

POLL_S = 0.05
MONITOR_INTERVAL_S = 0.05
INSPECT_INTERVAL_S = 0.25
CHUNK_BYTES = 65536
CHILD_GRACE_S = 5.0  # in-container grace between SIGTERM and SIGKILL of the native child
SETTLE_S = 2.0  # in-container wait for descendants to vanish before the report is written
KILL_SETTLE_S = 5.0  # host wait for a killed container's client to exit
HOST_GRACE_MARGIN_S = 5.0
VERSION_OUTPUT_BYTES = 4096
MODES = ("run", "version")


@dataclass(frozen=True)
class RunRecord:
    """The normalized observation plus the literal evidence the lane compares."""

    observation: runtime.DriverObservation
    evidence: dict[str, Any]
    inside_report: dict[str, Any] | None
    transcript: tuple[dict[str, Any], ...]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _read_jsonl(path: Path) -> tuple[dict[str, Any], ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ()
    entries = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # a line still being appended is not an event yet
        if isinstance(entry, dict):
            entries.append(entry)
    return tuple(entries)


def _feed(process: subprocess.Popen[bytes], prompt: bytes) -> None:
    """The prompt reaches the native child through stdin only; never argv."""
    try:
        process.stdin.write(prompt)
        process.stdin.close()
    except (BrokenPipeError, OSError):
        pass


class ContainedDriver:
    """One Run of the pinned CLI inside the verified containment."""

    def __init__(
        self,
        lane: VerifiedLane,
        *,
        script: Any,
        honor_term: bool = True,
        startup_failure: bool = False,
        child_grace_s: float = CHILD_GRACE_S,
        term_grace_s: float | None = None,
        output_cap: int = runtime.MAX_NATIVE_OUTPUT_BYTES,
    ) -> None:
        # ``honor_term`` and ``startup_failure`` are internal negative-test controls only.
        self.lane = lane
        self.script = script
        provider.validate_script(script)
        self.honor_term = honor_term
        self.startup_failure = startup_failure
        self.child_grace_s = child_grace_s
        # The host outlasts the launcher's own grace plus settle, so escalation is never a race.
        self.term_grace_s = (
            term_grace_s if term_grace_s is not None else child_grace_s + SETTLE_S + HOST_GRACE_MARGIN_S
        )
        self.output_cap = output_cap
        self.work_dir: Path | None = None

    def transcript_events(self) -> list[dict[str, Any]]:
        """Provider transcript entries visible so far (host bind mount); lets a caller cancel mid-run."""
        if self.work_dir is None:
            return []
        return list(_read_jsonl(self.work_dir / "transcript.jsonl"))

    def execute(
        self,
        *,
        model: str,
        definition_digest: str,
        prompt: str,
        timeout_s: int,
        cancellation: Callable[[], bool] | None,
        credential: str | None,
    ) -> runtime.DriverObservation:
        return self.run(
            model=model,
            definition_digest=definition_digest,
            prompt=prompt,
            timeout_s=timeout_s,
            cancellation=cancellation,
            credential=credential,
        ).observation

    def run(
        self,
        *,
        model: str,
        definition_digest: str,
        prompt: str,
        timeout_s: int,
        cancellation: Callable[[], bool] | None = None,
        credential: str | None = None,
        mode: str = "run",
    ) -> RunRecord:
        started = time.monotonic()
        if mode not in MODES:
            raise ValueError("mode must be run or version")
        if self._cancelled(cancellation):
            return self._not_started(model, definition_digest, timeout_s, started)
        if not isinstance(credential, str) or credential == "":
            raise ValueError("the runtime-only synthetic credential (canary) is required")
        prompt_bytes = prompt.encode("utf-8")
        if len(prompt_bytes) > runtime.MAX_PROMPT_BYTES:
            raise ValueError("prompt exceeds the F23 bound")
        profile = self.lane.profile
        podman = self.lane.podman
        invocation_base = len(podman.invocations)
        run_id, name = containment.new_name()
        environment = generated.allowlisted_environment(profile)
        root_config = generated.render_root_config(profile, credential=credential, model=model)
        if mode == "version":
            session_id, argv = None, ["--version"]
        else:
            session_id = generated.session_id(profile)
            argv = generated.harness_argv(model, session_id)
        binary = (
            profile.binary_container_path + ".absent"
            if self.startup_failure
            else profile.binary_container_path
        )
        layout = generated.container_layout(profile)
        run_dir, work = prepare_run_dir(self.lane.run_root, name, RUN_FILES)
        self.work_dir = work
        spec = {
            "mode": mode,
            "binary": binary,
            "argv": argv,
            "cwd": layout["project"],
            "env": environment,
            "root_config_template": root_config,
            "root_config_path": layout["root_config"],
            "runtime_dir": layout["runtime"],
            "ambient_root": generated.AMBIENT_ROOT,
            "stale_daemon_sockets": list(profile.stale_daemon_sockets),
            "provider": {
                "script": self.script,
                "response_mode": profile.provider_response_mode,
                "request_path": profile.provider_request_path,
            },
            "transcript_path": containment.WORK_MOUNT + "/transcript.jsonl",
            "report_path": containment.WORK_MOUNT + "/inside_report.json",
            "term_path": containment.WORK_MOUNT + "/term.json",
            "honor_term": self.honor_term,
            "child_grace_s": self.child_grace_s,
            "monitor_interval_s": MONITOR_INTERVAL_S,
            "settle_s": SETTLE_S,
            "limits": {
                "prompt_bytes": runtime.MAX_PROMPT_BYTES,
                "version_output_bytes": VERSION_OUTPUT_BYTES,
            },
        }
        write_readable(work / "launch.json", json.dumps(spec, sort_keys=True))
        command = containment.container_command(profile, "inside", containment.WORK_MOUNT + "/launch.json")
        arguments = containment.run_arguments(
            profile,
            name=name,
            run_id=run_id,
            harness_dir=run_dir / "harness",
            work_dir=work,
            mounts=[(profile.binary_host_path, profile.binary_container_path)],
            command=command,
        )
        state: dict[str, Any] = {
            "stdout": bytearray(),
            "stdout_bytes": 0,
            "stderr_bytes": 0,
            "stderr_sha256": hashlib.sha256(),
            "streamed": 0,
            "limit_hit": False,
            "cause": None,
            "term_sent": False,
            "kill_sent": False,
            "escalated_to_kill": False,
            "client_killed": False,
            "signal_failures": [],
            "returncode": None,
            "launcher_pid": 0,
            "host_pids": set(),
        }
        try:
            process = podman.spawn(arguments)
        except PreconditionFailure:
            shutil.rmtree(run_dir, ignore_errors=True)
            self.work_dir = None
            raise
        try:
            feeder = threading.Thread(target=_feed, args=(process, prompt_bytes), daemon=True)
            feeder.start()
            self._collect(process, name, started + timeout_s, cancellation, state)
            feeder.join(timeout=2)
            settled = time.monotonic()
            inside_report = _read_json(work / "inside_report.json")
            term_mark = _read_json(work / "term.json")
            transcript = _read_jsonl(work / "transcript.jsonl")
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream.close()
                except OSError:
                    pass
            cleanup = self._verify_cleanup(name, run_id, state["host_pids"], run_dir)
            cleanup_finished = time.monotonic()
        stdout_bytes = bytes(state["stdout"])
        if state["limit_hit"]:
            stdout_bytes = stdout_bytes[: stdout_bytes.rfind(b"\n") + 1]  # a cut line is not an event
        normalized = events.normalize(stdout_bytes.decode("utf-8", "replace"), profile.grammar)
        # The in-container port substitution is re-rendered on the host and compared by digest.
        root_config_expected = None
        if isinstance(inside_report, dict) and isinstance(inside_report.get("provider_port"), int):
            final = generated.render_final_config(root_config, inside_report["provider_port"])
            root_config_expected = generated.stable_digest(final.encode("utf-8"))
        if isinstance(inside_report, dict) and isinstance(inside_report.get("child_exit_code"), int):
            exit_code, exit_source = inside_report["child_exit_code"], "inside_report"
        else:
            exit_code, exit_source = state["returncode"], "podman"
        terminal = {"cancelled": "cancelled", "timed_out": "timed_out"}.get(
            state["cause"], normalized.terminal
        )
        observation = runtime.DriverObservation(
            admitted_session_id=session_id,
            event_session_ids=normalized.event_session_ids,
            terminal=terminal,
            exit_code=exit_code,
            output=normalized.output,
            streamed_bytes=state["streamed"],
            cleanup=cleanup["state"],
            usage=normalized.usage,
            failure=None,
        )
        evidence = {
            "run_id": run_id,
            "container_name": name,
            "mode": mode,
            "spawned": True,
            "argv": [binary, *argv],
            "session_id": session_id,
            "model": model,
            "definition_digest": definition_digest,
            "child_env": environment,
            "prompt_bytes": len(prompt_bytes),
            "prompt_on_argv": any(prompt.encode("utf-8") in part.encode("utf-8") for part in arguments),
            "stop_cause": state["cause"] or "eof",
            "limit_hit": state["limit_hit"],
            "streamed_bytes": state["streamed"],
            "stdout_bytes": state["stdout_bytes"],
            "stored_stdout_bytes": len(state["stdout"]),
            "stderr_bytes": state["stderr_bytes"],
            "stderr_sha256": state["stderr_sha256"].hexdigest(),
            "term_sent": state["term_sent"],
            "kill_sent": state["kill_sent"],
            "escalated_to_kill": state["escalated_to_kill"],
            "client_killed": state["client_killed"],
            "signal_failures": state["signal_failures"],
            "term_grace_s": self.term_grace_s,
            "child_grace_s": self.child_grace_s,
            "honor_term": self.honor_term,
            "startup_failure_control": self.startup_failure,
            "podman_returncode": state["returncode"],
            "exit_code": exit_code,
            "exit_source": exit_source,
            "elapsed_ms": int((settled - started) * 1000),
            "cleanup_ms": int((cleanup_finished - settled) * 1000),
            "timeout_s": timeout_s,
            "line_count": normalized.line_count,
            "unparseable_lines": normalized.unparseable_lines,
            "event_counts": normalized.event_counts,
            "tool_events": list(normalized.tool_events),
            "result_text_bytes": len(normalized.output.encode("utf-8")),
            "inside_report_present": inside_report is not None,
            "term_mark_present": term_mark is not None,
            "root_config_sha256_expected": root_config_expected,
            "root_config_sha256_observed": (inside_report or {}).get("root_config_sha256"),
            "transcript_entries": len(transcript),
            "transcript_requests": sum(1 for entry in transcript if entry.get("event") == "request"),
            "transcript_responses": sum(1 for entry in transcript if entry.get("event") == "response"),
            "podman_run_invocations": 1,
            "podman_invocations": [
                [invocation[0], invocation[1] if len(invocation) > 1 else ""]
                for invocation in podman.invocations[invocation_base:]
            ],
            "host_pids_recorded": len(state["host_pids"]),
            "cleanup_checks": cleanup["checks"],
            "cleanup": cleanup["state"],
        }
        # F24-03: the canary reaches the driver and the provider, never a record.
        evidence["canary_leaked"] = (
            credential in json.dumps(evidence, default=str)
            or credential in normalized.output
            or credential in json.dumps(inside_report, default=str)
            or any(credential in str(entry.get("body", "")) for entry in transcript)
        )
        return RunRecord(observation, evidence, inside_report, transcript)

    @staticmethod
    def _cancelled(cancellation: Callable[[], bool] | None) -> bool:
        return cancellation is not None and bool(cancellation())

    def _not_started(self, model: str, definition_digest: str, timeout_s: int, started: float) -> RunRecord:
        observation = runtime.DriverObservation(
            admitted_session_id=None,
            event_session_ids=(),
            terminal="cancelled",
            exit_code=None,
            output="",
            streamed_bytes=0,
            cleanup="not_started",
            usage=None,
            failure=None,
        )
        evidence = {
            "spawned": False,
            "stop_cause": "cancelled_before_admission",
            "model": model,
            "definition_digest": definition_digest,
            "timeout_s": timeout_s,
            "streamed_bytes": 0,
            "podman_run_invocations": 0,
            "podman_invocations": [],
            "run_dir_created": False,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "cleanup_checks": {},
            "cleanup": "not_started",
        }
        return RunRecord(observation, evidence, None, ())

    def _collect(
        self,
        process: subprocess.Popen[bytes],
        name: str,
        deadline: float,
        cancellation: Callable[[], bool] | None,
        state: dict[str, Any],
    ) -> None:
        podman = self.lane.podman
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ, "stdout")
        selector.register(process.stderr, selectors.EVENT_READ, "stderr")
        next_inspect = 0.0
        try:
            while selector.get_map():
                if self._cancelled(cancellation):
                    state["cause"] = "cancelled"
                    break
                if time.monotonic() >= deadline:
                    state["cause"] = "timed_out"
                    break
                if state["launcher_pid"] == 0 and time.monotonic() >= next_inspect:
                    next_inspect = time.monotonic() + INSPECT_INTERVAL_S
                    if process.poll() is None:
                        state["launcher_pid"] = podman.container_pid(name)
                if state["launcher_pid"]:
                    launcher = state["launcher_pid"]
                    state["host_pids"].add(launcher)
                    state["host_pids"].update(
                        containment.host_descendants(launcher, containment.process_table())
                    )
                for key, _ in selector.select(timeout=POLL_S):
                    chunk = os.read(key.fileobj.fileno(), CHUNK_BYTES)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    state["streamed"] += len(chunk)
                    if key.data == "stdout":
                        state["stdout_bytes"] += len(chunk)
                        room = self.output_cap - len(state["stdout"])
                        if room > 0:
                            state["stdout"] += chunk[:room]
                    else:
                        state["stderr_bytes"] += len(chunk)
                        state["stderr_sha256"].update(chunk)
                    if state["streamed"] > self.output_cap:
                        state["limit_hit"] = True
                        state["cause"] = "limit"
                        break
                if state["cause"]:
                    break
            if state["cause"] is None:
                state["returncode"] = process.wait(timeout=KILL_SETTLE_S)
            else:
                self._terminate(process, name, state)
        finally:
            selector.close()

    def _terminate(self, process: subprocess.Popen[bytes], name: str, state: dict[str, Any]) -> None:
        """SIGTERM, bounded grace, forced SIGKILL escalation, bounded settle."""
        self._signal(name, "TERM", state)
        state["term_sent"] = True
        try:
            state["returncode"] = process.wait(timeout=self.term_grace_s)
            return
        except subprocess.TimeoutExpired:
            pass
        self._signal(name, "KILL", state)
        state["kill_sent"] = True
        state["escalated_to_kill"] = True
        try:
            state["returncode"] = process.wait(timeout=KILL_SETTLE_S)
        except subprocess.TimeoutExpired:
            process.kill()
            state["client_killed"] = True
            state["returncode"] = process.wait(timeout=KILL_SETTLE_S)

    def _signal(self, name: str, signal_name: str, state: dict[str, Any]) -> None:
        try:
            self.lane.podman.kill(name, signal_name)
        except PreconditionFailure as failure:
            state["signal_failures"].append([signal_name, failure.code])

    def _verify_cleanup(self, name: str, run_id: str, host_pids: set[int], run_dir: Path) -> dict[str, Any]:
        """No residual owned state: container, lane label, host processes, run directory."""
        podman = self.lane.podman
        checks: dict[str, Any] = {}
        try:
            podman.rm_force(name)
            checks["container_absent"] = not podman.exists(name)
            checks["labeled_containers"] = podman.labeled_containers(f"{containment.RUN_LABEL}={run_id}")
        except PreconditionFailure as failure:
            checks["query_failure"] = failure.code
        ordered = sorted(host_pids)
        alive = containment.pids_alive(ordered)
        deadline = time.monotonic() + KILL_SETTLE_S
        while alive and time.monotonic() < deadline:
            time.sleep(POLL_S)
            alive = containment.pids_alive(ordered)
        checks["host_pids_recorded"] = len(ordered)
        checks["host_pids_alive"] = alive
        try:
            shutil.rmtree(run_dir)
        except OSError:
            pass
        checks["run_dir_removed"] = not run_dir.exists()
        verified = (
            "query_failure" not in checks
            and checks.get("container_absent") is True
            and checks.get("labeled_containers") == []
            and not alive
            and checks["run_dir_removed"] is True
        )
        state = "verified" if verified else "unverified" if "query_failure" in checks else "failed"
        self.work_dir = None
        return {"state": state, "checks": checks}
