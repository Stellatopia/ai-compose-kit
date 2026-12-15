"""Preconditions of the AI-F23 synthetic native lane: verify, then refuse. Never degrade.

Nothing here executes OpenCode.

(a) The pinned executable is verified by SHA-256 and against the operator-recorded version
    without being run, and is checked to be readable by the contained uid from a filesystem
    that allows execution.
(b) The containment facility answers every required property. A probe container from the pinned
    image digest (Python only, same security arguments as every harness run) reports uid/gid,
    interfaces, egress, DNS, rootfs mode, host home and host sentinel visibility, Seccomp,
    NoNewPrivs, effective capabilities, mount points and the container environment; each is
    asserted literally, and zero lane-labeled containers may remain afterwards.
(c) The generated environment and root configuration carry no ambient credential,
    configuration, skill, plugin or saved approval: the environment key set equals the
    allowlist plus the recorded native flags, the configuration denies every recorded action,
    and the container's environment and mounts hold only harness-owned values.

Any failure raises :class:`PreconditionFailure` with a stable code and the expected/observed
pair. There is no uncontained fallback.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_compose_kit import runtime
from native_harness import containment, generated
from native_harness.profile import HARNESS_ID, PINNED_UPSTREAM_COMMIT, NativeProfile
from native_harness.refusal import PreconditionFailure, expect, require

LANE_MODEL = "fixture/text"
PROBE_FILES = ("__init__.py", "probe_inside.py")
RUN_FILES = ("__init__.py", "inside.py", "provider.py", "ambient.py", "generated.py", "refusal.py")
PACKAGE_DIR = Path(__file__).resolve().parent
MINIMUM_IMAGE_PYTHON = (3, 8)


@dataclass(frozen=True)
class VerifiedLane:
    """What the lane may use after every precondition held."""

    profile: NativeProfile
    podman: containment.Podman
    run_root: Path
    probe: dict[str, Any]
    image_id: str
    binary_sha256: str
    generated_environment: dict[str, str]
    evidence: dict[str, Any]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_readable(path: Path, text: str) -> None:
    """Write a work-mount input the contained uid can read regardless of the host umask."""
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o644)


def prepare_run_dir(root: Path, name: str, files: tuple[str, ...]) -> tuple[Path, Path]:
    """A fresh host directory holding the read-only harness copy and the writable work mount."""
    run_dir = root / name
    run_dir.mkdir(mode=0o755)
    os.chmod(run_dir, 0o755)
    work = run_dir / "work"
    work.mkdir()
    os.chmod(work, 0o777)  # written by uid 65534 inside the container's user namespace
    harness = run_dir / "harness"
    package = harness / "native_harness"
    package.mkdir(parents=True)
    for name_ in files:
        shutil.copyfile(PACKAGE_DIR / name_, package / name_)
        os.chmod(package / name_, 0o644)
    for directory in (harness, package):
        os.chmod(directory, 0o755)
    return run_dir, work


def others_readable(path: Path, *, directory: bool) -> bool:
    """Whether an unrelated uid (the contained 65534, a subuid on the host) can read ``path``."""
    for component in (*reversed(path.parents), path):
        needed = 0o005 if directory or component != path else 0o004
        if component.stat().st_mode & needed != needed:
            return False
    return True


def verify(profile: NativeProfile, *, opt_in: str | None, run_root: str | None = None) -> VerifiedLane:
    require(
        opt_in == "1",
        "NOT_OPTED_IN",
        "AICOMPOSEKIT_TEST_NATIVE_LANE=1 is not set; the native lane runs only on an authorized node",
    )
    # (a) the pinned executable, never executed here
    expect(profile.harness_id, HARNESS_ID, "HARNESS_ID_MISMATCH", "profile harness id")
    expect(
        profile.harness_version,
        runtime.SUPPORTED_HARNESS_VERSION,
        "HARNESS_VERSION_MISMATCH",
        "profile harness version",
    )
    expect(
        profile.upstream_commit, PINNED_UPSTREAM_COMMIT, "UPSTREAM_COMMIT_MISMATCH", "profile upstream commit"
    )
    expect(
        profile.binary_version_recorded,
        runtime.SUPPORTED_HARNESS_VERSION,
        "BINARY_VERSION_UNRECORDED",
        "operator-recorded `opencode --version` output",
    )
    binary = Path(profile.binary_host_path)
    require(
        binary.is_absolute() and binary.is_file() and not binary.is_symlink(),
        "BINARY_MISSING",
        f"pinned executable is not a regular file: {binary}",
    )
    digest = sha256_file(binary)
    expect(digest, profile.binary_sha256, "BINARY_DIGEST_MISMATCH", "pinned executable SHA-256")
    require(
        others_readable(binary, directory=False),
        "BINARY_NOT_READABLE_BY_CONTAINMENT",
        f"pinned executable or a parent directory is not readable by others: {binary}",
    )
    require(
        not os.statvfs(binary.parent).f_flag & os.ST_NOEXEC,
        "BINARY_ON_NOEXEC_FILESYSTEM",
        f"pinned executable sits on a noexec filesystem: {binary.parent}",
    )

    # containment client: present, expected version, rootless, image present and never pulled
    podman_path = shutil.which("podman")
    require(podman_path is not None, "PODMAN_MISSING", "podman client not found on PATH")
    podman = containment.Podman(podman_path)
    expect(podman.version(), profile.podman_version, "PODMAN_VERSION_MISMATCH", "podman client version")
    expect(podman.rootless(), "true", "PODMAN_NOT_ROOTLESS", "podman rootless")
    code, stdout, _ = podman.capture(["image", "inspect", "--format", "{{.Id}}", profile.image_reference])
    require(
        code == 0,
        "IMAGE_NOT_PRESENT",
        f"pinned image is not present locally (never pulled): {profile.image_reference}",
    )
    image_id = stdout.decode("utf-8", "replace").strip()
    expect(
        podman.labeled_containers(containment.RUN_LABEL),
        [],
        "RESIDUAL_CONTAINERS",
        "lane-labeled containers present before the run (operator problem; nothing is removed)",
    )
    root = Path(run_root) if run_root else Path(tempfile.gettempdir())
    require(
        root.is_absolute()
        and root.is_dir()
        and others_readable(root, directory=True)
        and os.access(root, os.W_OK),
        "RUN_ROOT_REFUSED",
        f"run root must be an absolute, writable directory readable by others: {root}",
    )

    # (c) generated artifacts are deny-all and ambient-free, established before any container
    environment = generated.allowlisted_environment(profile)
    generated.render_root_config(profile, credential="precondition-canary", model=LANE_MODEL)

    # (b) the facility, probed with the same security arguments every harness run uses
    probe = _facility_probe(profile, podman, root)
    expect(
        podman.labeled_containers(containment.RUN_LABEL),
        [],
        "RESIDUAL_CONTAINERS",
        "lane-labeled containers remaining after the probe",
    )
    return VerifiedLane(
        profile=profile,
        podman=podman,
        run_root=root,
        probe=probe,
        image_id=image_id,
        binary_sha256=digest,
        generated_environment=environment,
        evidence={
            "podman_path": podman_path,
            "podman_version": podman.version(),
            "rootless": podman.rootless(),
            "image_id": image_id,
            "binary_sha256": digest,
            "binary_executed_on_host": False,
            "run_root": str(root),
            "probe": probe,
        },
    )


def _facility_probe(profile: NativeProfile, podman: containment.Podman, root: Path) -> dict[str, Any]:
    run_id, name = containment.new_name()
    sentinel_dir = Path(tempfile.mkdtemp(prefix="ack62-sentinel-"))  # host-only: never mounted
    sentinel = sentinel_dir / "host-sentinel.txt"
    sentinel.write_text("HOST-SENTINEL-NOT-FOR-THE-CONTAINER\n", encoding="utf-8")
    try:
        run_dir, work = prepare_run_dir(root, name, PROBE_FILES)
        try:
            spec = {
                "host_home": os.environ.get("HOME", "/nonexistent-home"),
                "host_sentinel_path": str(sentinel),
            }
            write_readable(work / "probe.json", json.dumps(spec))
            command = containment.container_command(
                profile, "probe_inside", containment.WORK_MOUNT + "/probe.json"
            )
            arguments = containment.run_arguments(
                profile,
                name=name,
                run_id=run_id,
                harness_dir=run_dir / "harness",
                work_dir=work,
                mounts=[(profile.binary_host_path, profile.binary_container_path)],
                command=command,
            )
            code, stdout, stderr_bytes = podman.capture(arguments, timeout_s=180.0)
            require(
                code == 0,
                "FACILITY_PROBE_FAILED",
                f"probe container exited with {code} ({stderr_bytes} stderr bytes; never surfaced)",
            )
            try:
                report = json.loads(stdout.decode("utf-8"))
            except ValueError:
                raise PreconditionFailure("FACILITY_PROBE_FAILED", "probe report is not JSON") from None
            _assert_facility(profile, report)
            return report
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
    finally:
        shutil.rmtree(sentinel_dir, ignore_errors=True)


def _assert_facility(profile: NativeProfile, report: dict[str, Any]) -> None:
    expect(report.get("uid"), profile.image_uid, "FACILITY_UID", "probe uid")
    expect(report.get("gid"), profile.image_gid, "FACILITY_GID", "probe gid")
    expect(report.get("interfaces"), ["lo"], "FACILITY_NETWORK", "probe interfaces")
    expect(
        [item.get("outcome") for item in report.get("egress", [])],
        ["denied", "denied"],
        "FACILITY_EGRESS",
        "probe egress",
    )
    expect(report.get("dns"), "failed", "FACILITY_DNS", "probe DNS")
    expect(report.get("rootfs_read_only"), True, "FACILITY_ROOTFS", "probe rootfs read-only")
    expect(report.get("host_home_visible"), False, "FACILITY_HOST_HOME", "probe host home visibility")
    expect(
        report.get("host_sentinel_visible"), False, "FACILITY_HOST_SENTINEL", "probe host sentinel visibility"
    )
    expect(report.get("seccomp"), 2, "FACILITY_SECCOMP", "probe Seccomp mode")
    expect(report.get("no_new_privs"), 1, "FACILITY_NO_NEW_PRIVS", "probe NoNewPrivs")
    expect(report.get("caps"), 0, "FACILITY_CAPABILITIES", "probe effective capability set")
    expect(report.get("tmp_writable"), True, "FACILITY_TMPFS", "probe tmpfs writability")
    expect(report.get("env_keys"), ["PATH"], "FACILITY_ENVIRONMENT", "probe container environment keys")
    version = str(report.get("python", "0.0"))
    require(
        tuple(int(part) for part in version.split(".")[:2]) >= MINIMUM_IMAGE_PYTHON,
        "FACILITY_PYTHON",
        f"image Python at {profile.image_python} is {version}; {MINIMUM_IMAGE_PYTHON} or newer is required",
    )
    points = {mount.get("point") for mount in report.get("mounts", [])}
    harness_mounts = {containment.PACKAGE_MOUNT, containment.WORK_MOUNT, profile.binary_container_path}
    expect(
        sorted(points & harness_mounts),
        sorted(harness_mounts),
        "FACILITY_MOUNTS",
        "harness mounts visible to the probe",
    )
    require(
        profile.runtime_dir in points and "/ack/home" in points and "/tmp" in points,
        "FACILITY_TMPFS_MOUNTS",
        "harness tmpfs mounts are not visible to the probe",
    )
