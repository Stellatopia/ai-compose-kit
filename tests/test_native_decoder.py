"""AI-F16 native integration baseline; requires a verified offline schema staging directory."""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from test_definition_contract import BUNDLE, GOLDEN, NATIVE, ROOT, encode

UPSTREAM = "e6b216fd824d02493c7696e0dd012ddead3e6135"
PROBE = ROOT / "specs" / "agent-definition" / "probes" / "opencode-v2-decode.ts"


def git(checkout, *args):
    result = subprocess.run(
        ["git", "-C", str(checkout), *args],
        capture_output=True,
        check=True,
        timeout=15,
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
    assert {p.relative_to(staging) for p in (staging / "src").rglob("*") if p.is_file()} == expected_paths


def resolve_pinned_bun(staging):
    # Prefer the exact packaged Bun binary inside staging; fall back to PATH only if absent.
    packaged = staging / "node_modules" / "@oven" / "bun-linux-x64" / "bin" / "bun"
    if packaged.exists():
        assert not packaged.is_symlink() and packaged.is_file()
        return str(packaged)
    found = shutil.which("bun")
    assert found, "Pinned Bun 1.4.4 binary not found in staging or PATH"
    return found


def build_product_export_cases(definition):
    """Build representative product exports and independent OpenCode V2.5.0 decoded oracles."""
    base_bundle = json.loads(BUNDLE)
    base_native = base_bundle["native_config"]
    base_oracle = {
        "description": "Reviews synthetic examples.",
        "system": "Report findings without executing tools.",
        "mode": "subagent",
        "model": {"providerID": "example-provider", "model": "example-model"},
        "steps": 8,
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
    }

    cases = []

    def add_case(name, bundle_obj, expected_oracle, *, expected_raw_model=None):
        raw_bundle = encode(bundle_obj)
        validated = definition.validate_bundle(raw_bundle)
        exported_bytes = definition.export_native(validated)
        expected_native_bytes = encode({"agents": {bundle_obj["definition_id"]: bundle_obj["native_config"]}})
        assert exported_bytes == expected_native_bytes
        exported_doc = json.loads(exported_bytes)
        if expected_raw_model is not None:
            assert exported_doc["agents"][bundle_obj["definition_id"]]["model"] == expected_raw_model
        cases.append(
            {
                "name": name,
                "id": bundle_obj["definition_id"],
                "exported": exported_doc,
                "expected": expected_oracle,
            }
        )

    # 1. Exact baseline fixture export (also verify direct GOLDEN export equality).
    direct_export = definition.export_native(GOLDEN)
    assert direct_export == encode(json.loads(NATIVE))
    cases.append(
        {
            "name": "baseline-fixture",
            "id": "ack-reviewer",
            "exported": json.loads(direct_export),
            "expected": base_oracle,
        }
    )

    # 2. Short model with nested path and #variant (raw export stays short; upstream normalizes).
    short_variant = json.loads(BUNDLE)
    short_variant["native_config"]["model"] = "example-provider/org/model#low"
    add_case(
        "short-model-with-variant",
        short_variant,
        {**base_oracle, "model": {"providerID": "example-provider", "model": "org/model", "variant": "low"}},
        expected_raw_model="example-provider/org/model#low",
    )

    # 3. Explicit model object with variant.
    explicit_with_variant = json.loads(BUNDLE)
    explicit_model = {"providerID": "example-provider", "model": "org/model", "variant": "low"}
    explicit_with_variant["native_config"]["model"] = explicit_model
    add_case(
        "explicit-model-with-variant",
        explicit_with_variant,
        {**base_oracle, "model": explicit_model},
        expected_raw_model=explicit_model,
    )

    # 4. Explicit model object without variant.
    explicit_no_variant = json.loads(BUNDLE)
    explicit_plain = {"providerID": "example-provider", "model": "org/model"}
    explicit_no_variant["native_config"]["model"] = explicit_plain
    add_case(
        "explicit-model-without-variant",
        explicit_no_variant,
        {**base_oracle, "model": explicit_plain},
        expected_raw_model=explicit_plain,
    )

    # 5-7. All three modes with optional fields omitted.
    for mode in ("primary", "subagent", "all"):
        minimal = json.loads(BUNDLE)
        minimal["definition_id"] = "ack-mode-" + mode
        minimal["native_config"] = {
            "description": base_native["description"],
            "system": base_native["system"],
            "mode": mode,
            "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        }
        add_case(
            "minimal-mode-" + mode,
            minimal,
            {
                "description": base_oracle["description"],
                "system": base_oracle["system"],
                "mode": mode,
                "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
            },
        )

    # 8. Ordered allow/deny/ask rules including repetitions plus disabled, hidden and hex color.
    ordered_rules = [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "shell", "resource": "*", "effect": "ask"},
        {"action": "read", "resource": "*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "deny"},
    ]
    rich = json.loads(BUNDLE)
    rich["definition_id"] = "ack-ordered-rules"
    rich["native_config"].update(
        permissions=ordered_rules,
        disabled=True,
        hidden=False,
        color="#12Ab34",
    )
    add_case(
        "ordered-permissions-and-optional-fields",
        rich,
        {
            **base_oracle,
            "permissions": ordered_rules,
            "disabled": True,
            "hidden": False,
            "color": "#12Ab34",
        },
    )

    # 9. Empty permissions array plus opposite boolean flags, roundtripped via import_native -> export_native.
    empty_native_doc = {
        "agents": {
            "ack-empty-perms": {
                **base_native,
                "permissions": [],
                "disabled": False,
                "hidden": True,
            }
        }
    }
    imported = definition.import_native(encode(empty_native_doc), name="Empty Permissions", revision=2)
    exported_empty = definition.export_native(imported)
    assert exported_empty == encode(empty_native_doc)
    cases.append(
        {
            "name": "empty-permissions-via-import-native",
            "id": "ack-empty-perms",
            "exported": json.loads(exported_empty),
            "expected": {
                **base_oracle,
                "permissions": [],
                "disabled": False,
                "hidden": True,
            },
        }
    )

    return cases


def test_product_exports_decode_with_pinned_upstream(tmp_path):
    # Acquisition and execution are distinct. The operator prepares the staging tree,
    # verifies dependency provenance and runs this test in a network-isolated disposable environment.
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
    bun = resolve_pinned_bun(staging)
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
    version = subprocess.run(
        [bun, "--version"],
        env=env,
        cwd=staging,
        capture_output=True,
        check=True,
        timeout=10,
    )
    assert version.stdout.decode().strip() == "1.4.4"

    definition = importlib.import_module("ai_compose_kit.definition")
    cases = build_product_export_cases(definition)
    manifest_file = tmp_path / "product-exports.json"
    manifest_file.write_text(json.dumps({"cases": cases}), encoding="utf-8")

    test_dir = staging / "test"
    test_dir.mkdir(exist_ok=True)
    assert not test_dir.is_symlink()
    script = test_dir / "ack-f16-native-probe.ts"
    # Exclusive creation; never replace an upstream or pre-existing file.
    with script.open("xb") as handle:
        handle.write(PROBE.read_bytes())
    try:
        result = subprocess.run(
            [bun, "run", "--no-install", str(script), "--cases", str(manifest_file)],
            env=env,
            cwd=staging,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, "Pinned upstream decoder failed: " + result.stderr.decode(
            errors="replace"
        )
        expected_summary = (
            f"PASS: {len(cases)} product-export decoded-value cases; "
            "9 malformed-field negative controls; 1 invalid-color non-equivalence control"
        )
        assert expected_summary in result.stdout.decode()
    finally:
        script.unlink()
