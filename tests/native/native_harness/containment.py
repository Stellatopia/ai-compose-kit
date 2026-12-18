"""Podman containment for the AI-F23 synthetic native lane.

One security argument set is shared by the facility probe and every harness run, so the
properties the precondition verified are exactly the properties each run has. Every podman
invocation is recorded in order, nothing is ever pulled, and every container carries the run
label so residual owned state can be counted rather than assumed absent.
"""

from __future__ import annotations

import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

from native_harness.refusal import PreconditionFailure

RUN_LABEL = "ai.stellatopia.ack62.run"
LANE_LABEL = "ai.stellatopia.ack62.lane"
LANE_LABEL_VALUE = "native"
CONTAINER_PREFIX = "ack62-"
# The podman client needs the operator's own tool configuration (user namespace runtime
# directory, containers.conf); no other ambient value is passed on to it.
PODMAN_CLIENT_ENV = (
    "PATH",
    "HOME",
    "XDG_RUNTIME_DIR",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "DBUS_SESSION_BUS_ADDRESS",
    "_CONTAINERS_USERNS_CONFIGURED",
    "CONTAINERS_CONF",
    "CONTAINERS_STORAGE_CONF",
    "CONTAINERS_REGISTRIES_CONF",
)
PODMAN_CLIENT_TIMEOUT_S = 60.0
CAPTURE_LIMIT_BYTES = 1024 * 1024
PYTHON_FLAGS = ("-B", "-E", "-s")
PACKAGE_MOUNT = "/harness"
WORK_MOUNT = "/work"


def podman_client_environment() -> dict[str, str]:
    return {key: os.environ[key] for key in PODMAN_CLIENT_ENV if key in os.environ}


def security_arguments(profile: Any) -> list[str]:
    """Nonroot, ``lo`` only, read-only rootfs, all capabilities dropped, no new privileges."""
    return [
        "--user",
        f"{profile.image_uid}:{profile.image_gid}",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "256",  # threads count too; the pinned runtime's thread pools must not be starved
        "--memory",
        "1g",
    ]


def tmpfs_arguments(profile: Any) -> list[str]:
    """Writable state exists only on harness-owned tmpfs mounts that vanish with the container."""
    return [
        "--mount",
        "type=tmpfs,destination=/tmp,tmpfs-size=16m",
        "--mount",
        "type=tmpfs,destination=/ack/home,tmpfs-size=64m",
        "--mount",
        f"type=tmpfs,destination={profile.runtime_dir},tmpfs-size=1m",
        "--mount",
        "type=tmpfs,destination=/ack/ambient,tmpfs-size=16m",
    ]


def run_arguments(
    profile: Any,
    *,
    name: str,
    run_id: str,
    harness_dir: Path,
    work_dir: Path,
    mounts: list[tuple[str, str]],
    command: list[str],
) -> list[str]:
    arguments = ["run", "--name", name, "--rm", "--pull", "never", "--interactive"]
    arguments += security_arguments(profile)
    arguments += tmpfs_arguments(profile)
    arguments += ["--label", f"{RUN_LABEL}={run_id}", "--label", f"{LANE_LABEL}={LANE_LABEL_VALUE}"]
    arguments += ["--volume", f"{harness_dir}:{PACKAGE_MOUNT}:ro", "--volume", f"{work_dir}:{WORK_MOUNT}:rw"]
    for source, destination in mounts:
        arguments += ["--volume", f"{source}:{destination}:ro"]
    arguments += ["--workdir", PACKAGE_MOUNT, "--env", "PATH=/usr/local/bin:/usr/bin:/bin"]
    arguments += [profile.image_reference, *command]
    return arguments


def container_command(profile: Any, module: str, *arguments: str) -> list[str]:
    """The image's own Python runs one harness module in isolated mode from the read-only mount."""
    return [profile.image_python, *PYTHON_FLAGS, "-m", f"native_harness.{module}", *arguments]


def new_name() -> tuple[str, str]:
    run_id = secrets.token_hex(6)
    return run_id, CONTAINER_PREFIX + run_id


class Podman:
    """Every podman call goes through here and is recorded."""

    def __init__(self, executable: str) -> None:
        self.executable = executable
        self.invocations: list[list[str]] = []

    def capture(
        self, arguments: list[str], *, timeout_s: float = PODMAN_CLIENT_TIMEOUT_S
    ) -> tuple[int, bytes, int]:
        self.invocations.append(list(arguments))
        try:
            completed = subprocess.run(
                [self.executable, "--log-level", "error", *arguments],
                env=podman_client_environment(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise PreconditionFailure(
                "PODMAN_UNAVAILABLE", f"podman {arguments[0]} did not answer within {timeout_s}s"
            ) from None
        if len(completed.stdout) > CAPTURE_LIMIT_BYTES:
            raise PreconditionFailure(
                "PODMAN_OUTPUT_LIMIT", f"podman {arguments[0]} exceeded the capture bound"
            )
        return completed.returncode, completed.stdout, len(completed.stderr)

    def query(self, arguments: list[str]) -> str:
        code, stdout, _ = self.capture(arguments)
        if code != 0:
            raise PreconditionFailure("PODMAN_QUERY_FAILED", f"podman {arguments[0]} exited with {code}")
        return stdout.decode("utf-8", "replace")

    def version(self) -> str:
        return self.query(["version", "--format", "{{.Client.Version}}"]).strip()

    def rootless(self) -> str:
        return self.query(["info", "--format", "{{.Host.Security.Rootless}}"]).strip()

    def labeled_containers(self, label: str) -> list[str]:
        return self.query(["ps", "-a", "--filter", f"label={label}", "--format", "{{.ID}}"]).split()

    def exists(self, name: str) -> bool:
        code, _, _ = self.capture(["container", "exists", name])
        if code not in (0, 1):
            raise PreconditionFailure("PODMAN_QUERY_FAILED", f"podman container exists exited with {code}")
        return code == 0

    def container_pid(self, name: str) -> int:
        """Host PID of the container's PID 1; 0 while the container is not running."""
        code, stdout, _ = self.capture(["inspect", "--format", "{{.State.Pid}}", name])
        if code != 0:
            return 0
        try:
            return int(stdout.decode("utf-8", "replace").strip() or 0)
        except ValueError:
            return 0

    def kill(self, name: str, signal_name: str) -> None:
        self.capture(["kill", "--signal", signal_name, name], timeout_s=30.0)

    def rm_force(self, name: str) -> None:
        self.capture(["rm", "--force", name], timeout_s=60.0)

    def spawn(self, arguments: list[str]) -> subprocess.Popen[bytes]:
        self.invocations.append(list(arguments))
        try:
            return subprocess.Popen(
                [self.executable, "--log-level", "error", *arguments],
                env=podman_client_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError:
            raise PreconditionFailure("PODMAN_UNAVAILABLE", "podman run could not be started") from None


def process_table() -> dict[int, tuple[int, str]]:
    parents = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as handle:
                stat = handle.read().decode("utf-8", "replace")
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 1 :].split()
        if len(fields) > 2:
            parents[int(entry)] = (int(fields[1]), fields[0])
    return parents


def host_descendants(root_pid: int, parents: dict[int, tuple[int, str]] | None = None) -> list[int]:
    """Every host process whose parent chain reaches ``root_pid`` (container processes included)."""
    table = process_table() if parents is None else parents
    result: set[int] = set()
    frontier = [root_pid]
    while frontier:
        current = frontier.pop()
        children = [pid for pid, (ppid, _) in table.items() if ppid == current]
        result.update(children)
        frontier.extend(children)
    return sorted(result)


def pids_alive(pids: list[int]) -> list[int]:
    """Those of ``pids`` still present and not reaped-pending zombies (one /proc scan)."""
    parents = process_table()
    return [pid for pid in pids if pid in parents and parents[pid][1] != "Z"]
