"""Containment facility probe, executed inside a probe container from the pinned image digest.

Python only: nothing here touches OpenCode. Prints one JSON report on stdout. The host-side
precondition asserts each required property literally from that report.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from typing import Any

# Documentation ranges (RFC 5737 / RFC 3849): never a real destination.
EGRESS_TARGETS = (("192.0.2.1", 9), ("2001:db8::1", 9))
DNS_NAME = "opencode.ai"


def _interfaces() -> list[str]:
    with open("/proc/net/dev", encoding="ascii") as handle:
        lines = handle.read().splitlines()[2:]
    return sorted(line.split(":")[0].strip() for line in lines if ":" in line)


def _status(field: str, base: int = 10) -> int | None:
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith(field + ":"):
                return int(line.split()[1], base)
    return None


def _egress() -> list[dict[str, str]]:
    results = []
    for address, port in EGRESS_TARGETS:
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.settimeout(2.0)
                probe.connect((address, port))
            results.append({"address": address, "outcome": "connected"})
        except OSError:
            results.append({"address": address, "outcome": "denied"})
    return results


def _dns() -> str:
    try:
        socket.getaddrinfo(DNS_NAME, 443)
    except OSError:
        return "failed"
    return "resolved"


def _mounts() -> list[dict[str, str]]:
    mounts = []
    with open("/proc/self/mountinfo", encoding="ascii") as handle:
        for line in handle:
            fields = line.split()
            mounts.append({"root": fields[3], "point": fields[4]})
    return mounts


def _tmp_writable() -> bool:
    path = "/tmp/ack62-probe"
    try:
        with open(path, "w", encoding="ascii") as handle:
            handle.write("probe")
        os.unlink(path)
    except OSError:
        return False
    return True


def report(spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "uid": os.getuid(),
        "gid": os.getgid(),
        "python": sys.version.split()[0],
        "interfaces": _interfaces(),
        "rootfs_read_only": bool(os.statvfs("/").f_flag & os.ST_RDONLY),
        "host_home_visible": os.path.exists(spec["host_home"]),
        "host_sentinel_visible": os.path.exists(spec["host_sentinel_path"]),
        "seccomp": _status("Seccomp"),
        "no_new_privs": _status("NoNewPrivs"),
        "caps": _status("CapEff", 16),
        "egress": _egress(),
        "dns": _dns(),
        "mounts": _mounts(),
        "tmp_writable": _tmp_writable(),
        "env_keys": sorted(os.environ),
    }


def main(argv: list[str]) -> int:
    with open(argv[0], encoding="utf-8") as handle:
        spec = json.load(handle)
    sys.stdout.write(json.dumps(report(spec), sort_keys=True, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
