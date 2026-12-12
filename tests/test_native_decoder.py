"""AI-F16 native integration candidate; requires a verified offline schema staging directory."""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from test_definition_contract import GOLDEN, NATIVE, ROOT, encode

UPSTREAM = "e6b216fd824d02493c7696e0dd012ddead3e6135"
PROBE = ROOT / "specs" / "agent-definition" / "probes" / "opencode-v2-decode.ts"
EXPECTED = (
    "PASS: 8 positive decoded-value cases; 9 malformed-field negative controls; "
    "1 invalid-color non-equivalence control"
)


def git(checkout, *args):
    result = subprocess.run(
        ["git", "-C", str(checkout), *args],
        capture_output=True, check=True, timeout=15,
    )
    return result.stdout


def verify_staged_source(checkout, staging):
    # Compare actual staged source files to the exact upstream Git tree, not a mutable schema URL.
    assert git(checkout, "rev-parse", "HEAD").decode().strip() == UPSTREAM
    entries = git(checkout, "ls-tree", "-r", "-z", UPSTREAM, "--", "packages/schema/src")
    expected_paths = set()
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, filename = entry.split(b"\t", 1)
        mode, kind, sha = meta.decode().split()
        assert mode in ("100644", "100755") and kind == "blob"
        relative = Path(filename.decode()).relative_to("packages/schema")
        expected_paths.add(relative)
        file = staging / relative
        assert not file.is_symlink() and file.is_file()
        data = file.read_bytes()
        blob = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        assert blob == sha
    assert expected_paths
    assert {
        p.relative_to(staging) for p in (staging / "src").rglob("*") if p.is_file()
    } == expected_paths


def test_product_export_decodes_with_pinned_upstream(tmp_path):
    # Acquisition and execution are distinct. The operator prepares the staging tree,
    # verifies dependency provenance and runs this test in an offline disposable environment.
    assert os.environ.get("AICOMPOSEKIT_TEST_NATIVE_ISOLATED") == "1"
    checkout = Path(os.environ["AICOMPOSEKIT_TEST_OPENCODE_CHECKOUT"]).resolve()
    staging = Path(os.environ["AICOMPOSEKIT_TEST_OPENCODE_SCHEMA_DIR"]).resolve()
    assert staging != checkout and not staging.is_relative_to(checkout)
    assert not staging.is_relative_to(ROOT) and not ROOT.is_relative_to(staging)
    verify_staged_source(checkout, staging)
    for package, version in [("effect", "4.1.0"), ("@standard-schema/spec", "1.1.0")]:
        manifest = staging / "node_modules" / package / "package.json"
        assert json.loads(manifest.read_text())["version"] == version
    assert not list(staging.glob(".env*")), "Unexpected environment file in schema staging"
    assert not (staging / "bunfig.toml").exists(), "Unexpected runtime configuration"
    bun = shutil.which("bun")
    assert bun
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": os.defpath,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "CI": "1",
    }
    version = subprocess.run([bun, "--version"], env=env, cwd=staging,
                             capture_output=True, check=True, timeout=10)
    assert version.stdout.decode().strip() == "1.4.4"

    definition = importlib.import_module("ai_compose_kit.definition")
    exported = definition.export_native(GOLDEN)
    assert exported == encode(json.loads(NATIVE))
    fixture = tmp_path / "native-export.json"
    fixture.write_bytes(exported)
    test_dir = staging / "test"
    test_dir.mkdir(exist_ok=True)
    assert not test_dir.is_symlink()
    script = test_dir / "ack-f16-native-probe.ts"
    # Exclusive creation; never replace an upstream or pre-existing file.
    with script.open("xb") as handle:
        handle.write(PROBE.read_bytes())
    try:
        result = subprocess.run(
            [bun, "run", "--no-install", str(script), str(fixture)],
            env=env, cwd=staging, capture_output=True, timeout=30, check=False,
        )
        assert result.returncode == 0, "Pinned upstream decoder probe failed"
        assert EXPECTED in result.stdout.decode()
    finally:
        script.unlink()
