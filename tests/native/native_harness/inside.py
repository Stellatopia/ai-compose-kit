"""In-container launcher of the AI-F23 synthetic native lane (runs as the container's PID 1).

Executed inside verified containment from the pinned image's own Python, never on the host.
It plants the ambient negative controls, starts the deterministic loopback provider on
``127.0.0.1:0``, renders the generated root configuration with the provider port, spawns the
pinned CLI with exactly the allowlisted environment it is given (prompt on the child's stdin),
forwards SIGTERM then escalates to SIGKILL after a bounded grace, monitors processes, listeners
and lease entries, and writes one bounded JSON report. The container's stdout and stderr are
the native child's own streams, untouched, so the host counts native bytes as streamed.

Supplied by the host, never assumed here: the CLI argv beyond ``run --format json --standalone``
and the prompt-on-stdin convention, the root configuration schema, the lease directory, the
endpoint where a shared or background server would be discovered, the provider wire shape.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import ambient, generated
from .provider import ScriptedProvider

EXIT_STARTUP_FAILURE = 97
EXIT_LAUNCHER_ERROR = 98
LOOPBACK_ADDRESSES = {"tcp": "0100007F", "tcp6": "00000000000000000000000001000000"}


def _processes() -> dict[int, dict[str, Any]]:
    result = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open(f"/proc/{pid}/stat", "rb") as handle:
                stat = handle.read().decode("utf-8", "replace")
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                raw = handle.read()
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 1 :].split()
        result[pid] = {
            "ppid": int(fields[1]),
            "state": fields[0],
            "cmdline": [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part],
        }
    return result


def _listening() -> list[dict[str, Any]]:
    """Every TCP listener in this network namespace: port, loopback flag, socket inode."""
    result = []
    for name, loopback in LOOPBACK_ADDRESSES.items():
        try:
            with open(f"/proc/net/{name}", encoding="ascii") as handle:
                lines = handle.read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 10 or fields[3] != "0A":
                continue
            address, _, port = fields[1].rpartition(":")
            result.append(
                {"port": int(port, 16), "loopback": address.upper() == loopback, "inode": int(fields[9])}
            )
    return result


def _socket_inodes(pid: int) -> set[int]:
    inodes = set()
    try:
        descriptors = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return inodes
    for descriptor in descriptors:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{descriptor}")
        except OSError:
            continue
        if target.startswith("socket:[") and target.endswith("]"):
            inodes.add(int(target[8:-1]))
    return inodes


def _environ(pid: int) -> dict[str, str]:
    try:
        with open(f"/proc/{pid}/environ", "rb") as handle:
            raw = handle.read()
    except OSError:
        return {}
    result = {}
    for part in raw.split(b"\0"):
        if b"=" in part:
            key, _, value = part.decode("utf-8", "replace").partition("=")
            result[key] = value
    return result


def _fd0(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return ""


def _is_private_server(cmdline: list[str]) -> bool:
    """The standalone private server as the architecture note records it: ``serve --stdio --port 0``."""
    return "serve" in cmdline and "--stdio" in cmdline and "--port" in cmdline and "0" in cmdline


def _kill_group(child: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _residual_processes() -> list[list[str]]:
    """Processes still running in the container besides PID 1 and this launcher (zombies excluded)."""
    return [
        info["cmdline"]
        for pid, info in _processes().items()
        if pid not in (1, os.getpid()) and info["state"] != "Z"
    ]


def _write_json(path: str, document: dict[str, Any]) -> None:
    target = Path(path)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(document, handle, sort_keys=True, separators=(",", ":"))
        handle.write("\n")
    os.chmod(target, 0o644)


class Monitor(threading.Thread):
    """Samples processes, TCP listeners and lease entries while the native child runs."""

    def __init__(self, interval_s: float, runtime_dir: str) -> None:
        super().__init__(daemon=True)
        self.interval_s = interval_s
        self.runtime_dir = runtime_dir
        self.stop = threading.Event()
        self.processes: dict[int, dict[str, Any]] = {}
        self.listeners: dict[int, dict[str, Any]] = {}
        self.lease_entries: set[str] = set()
        self.serve: dict[str, Any] | None = None
        self.samples = 0

    def run(self) -> None:
        while not self.stop.wait(self.interval_s):
            self.sample()

    def sample(self) -> None:
        self.samples += 1
        listening = _listening()
        for pid, info in _processes().items():
            if pid in (1, os.getpid()):
                continue
            self.processes.setdefault(pid, info)
            if _is_private_server(info["cmdline"]):
                password = _environ(pid).get("OPENCODE_PASSWORD")
                inodes = _socket_inodes(pid)
                self.serve = {
                    "pid": pid,
                    "cmdline": info["cmdline"],
                    "stdin_is_pipe": _fd0(pid).startswith("pipe["),
                    "password_present": password is not None,
                    "password_sha256": hashlib.sha256(password.encode("utf-8")).hexdigest()[:16]
                    if password
                    else None,
                    "ports": sorted({item["port"] for item in listening if item["inode"] in inodes}),
                }
        for item in listening:
            self.listeners[item["inode"]] = item
        try:
            self.lease_entries |= set(os.listdir(self.runtime_dir))
        except OSError:
            pass

    def summary(self) -> dict[str, Any]:
        return {
            "monitor_samples": self.samples,
            "processes_during": [self.processes[pid]["cmdline"] for pid in sorted(self.processes)],
            "listeners_during": sorted({item["port"] for item in self.listeners.values()}),
            "non_loopback_listeners": sorted(
                {item["port"] for item in self.listeners.values() if not item["loopback"]}
            ),
            "lease_entries_during": sorted(self.lease_entries),
            "serve": self.serve,
        }


class StaleDaemons:
    """Fake shared/background server endpoints: live unix listeners that only count connections."""

    def __init__(self) -> None:
        self._servers: list[socket.socket] = []
        self._lock = threading.Lock()
        self._closing = threading.Event()
        self.connections: dict[str, int] = {}
        self.failed: list[str] = []

    def start(self, paths: list[str]) -> None:
        for path in paths:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if os.path.exists(path):
                    os.unlink(path)
                server.bind(path)
                server.listen(8)
            except OSError:
                server.close()
                self.failed.append(path)
                continue
            server.settimeout(0.2)
            self.connections[path] = 0
            self._servers.append(server)
            threading.Thread(target=self._accept, args=(path, server), daemon=True).start()

    def _accept(self, path: str, server: socket.socket) -> None:
        while not self._closing.is_set():
            try:
                connection, _ = server.accept()
            except OSError:
                continue
            with self._lock:
                self.connections[path] += 1
            connection.close()

    def close(self) -> None:
        self._closing.set()
        for server in self._servers:
            server.close()


def _read_prompt(limit: int) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = sys.stdin.buffer.read(65536)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > limit:
            raise ValueError("prompt exceeds the bound")
        chunks.append(chunk)


def _install_term_handler(
    spec: dict[str, Any], child: subprocess.Popen[bytes], report: dict[str, Any]
) -> None:
    def escalate() -> None:
        if child.poll() is None:
            _kill_group(child)
            report["child_killed_after_grace"] = True

    def handler(signum: int, _frame: object) -> None:
        # As PID 1 the kernel ignores unhandled signals; every receipt is recorded first.
        report["term_received"] = True
        try:
            _write_json(spec["term_path"], {"signal": signum, "pid": os.getpid()})
        except OSError:
            report["term_record_failed"] = True
        if spec["honor_term"] and child.poll() is None:
            child.send_signal(signal.SIGTERM)
            report["term_forwarded"] = True
            timer = threading.Timer(spec["child_grace_s"], escalate)
            timer.daemon = True
            timer.start()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


def _finish(
    report: dict[str, Any],
    spec: dict[str, Any],
    child: subprocess.Popen[bytes] | None,
    provider: ScriptedProvider | None,
    monitor: Monitor | None,
    daemons: StaleDaemons,
    sentinel_path: str,
) -> None:
    if monitor is not None:
        monitor.stop.set()
        monitor.join(timeout=5)
    if provider is not None:
        provider.shutdown()
    if child is not None and child.poll() is None:
        _kill_group(child)
        child.wait(timeout=5)
    daemons.close()
    report["stale_daemon_paths"] = sorted(daemons.connections)
    report["stale_daemon_paths_failed"] = sorted(daemons.failed)
    report["stale_daemon_connections"] = {
        path: daemons.connections[path] for path in sorted(daemons.connections)
    }
    if monitor is not None:
        report.update(monitor.summary())
    deadline = time.monotonic() + spec["settle_s"]
    residual = _residual_processes()
    while residual and time.monotonic() < deadline:
        time.sleep(0.05)
        residual = _residual_processes()
    try:
        lease_after = sorted(os.listdir(spec["runtime_dir"]))
    except OSError:
        lease_after = ["<unreadable>"]
    report.update(
        residual_processes_after=residual,
        residual_listeners_after=sorted({item["port"] for item in _listening()}),
        lease_entries_after=lease_after,
    )
    report["ambient"] = ambient.observe(spec["ambient_root"])
    report["sentinel_path"] = sentinel_path
    try:
        _write_json(spec["report_path"], report)
    except OSError:
        pass  # nothing else can be recorded; the host reads the absence of a report literally


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    os.umask(0o022)
    report: dict[str, Any] = {
        "mode": spec["mode"],
        "child_spawned": False,
        "launcher_pid": os.getpid(),
        "launcher_env_keys": sorted(os.environ),
        "python": sys.version.split()[0],
        "term_received": False,
        "term_forwarded": False,
        "child_killed_after_grace": False,
    }
    sentinel_path = ""
    daemons = StaleDaemons()
    provider = None
    child = None
    monitor = None
    exit_code = EXIT_LAUNCHER_ERROR
    try:
        sentinel_path = ambient.plant(spec["ambient_root"])
        daemons.start(spec["stale_daemon_sockets"])
        if spec["mode"] == "run":
            prompt = _read_prompt(spec["limits"]["prompt_bytes"])
            provider = ScriptedProvider(
                spec["provider"]["script"],
                response_mode=spec["provider"]["response_mode"],
                request_path=spec["provider"]["request_path"],
                transcript_path=spec["transcript_path"],
            )
            provider.start()
            final = generated.render_final_config(spec["root_config_template"], provider.port)
            target = Path(spec["root_config_path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(final, encoding="utf-8")
            report.update(  # the configuration text itself carries the canary and is never reported
                provider_port=provider.port,
                root_config_sha256=generated.stable_digest(final.encode("utf-8")),
                root_config_bytes=len(final.encode("utf-8")),
                child_argv=[spec["binary"], *spec["argv"]],
                child_env=spec["env"],
                child_cwd=spec["cwd"],
            )
            child = subprocess.Popen(
                [spec["binary"], *spec["argv"]],
                cwd=spec["cwd"],
                env=spec["env"],
                stdin=subprocess.PIPE,
                stdout=None,
                stderr=None,
                start_new_session=True,
            )
            report["child_spawned"] = True
            _install_term_handler(spec, child, report)
            monitor = Monitor(spec["monitor_interval_s"], spec["runtime_dir"])
            monitor.start()
            monitor.sample()
            try:
                child.stdin.write(prompt)
                child.stdin.close()
            except BrokenPipeError:
                pass
            child.wait()
        else:
            child = subprocess.Popen(
                [spec["binary"], *spec["argv"]],
                cwd=spec["cwd"],
                env=spec["env"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            report["child_spawned"] = True
            _install_term_handler(spec, child, report)
            monitor = Monitor(spec["monitor_interval_s"], spec["runtime_dir"])
            monitor.start()
            monitor.sample()
            out, err = child.communicate(timeout=30)
            limit = spec["limits"]["version_output_bytes"]
            report.update(
                version_stdout=out[:limit].decode("utf-8", "replace"),
                version_stdout_bytes=len(out),
                version_stderr_bytes=len(err),
                version_output_bounded=len(out) <= limit,
            )
        code = child.returncode
        report["child_exit_code"] = code if code is None or code >= 0 else 128 - code
        report["child_terminated_by"] = (
            "kill" if report["child_killed_after_grace"] else "term" if report["term_forwarded"] else "exit"
        )
        exit_code = EXIT_LAUNCHER_ERROR if code is None else report["child_exit_code"]
    except FileNotFoundError as error:
        report["startup_failure"] = error.__class__.__name__
        exit_code = EXIT_STARTUP_FAILURE
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:  # class recorded, never the text
        report["launcher_error"] = error.__class__.__name__
        exit_code = EXIT_LAUNCHER_ERROR
        if child is not None:
            _kill_group(child)
    finally:
        _finish(report, spec, child, provider, monitor, daemons, sentinel_path)
    return exit_code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
