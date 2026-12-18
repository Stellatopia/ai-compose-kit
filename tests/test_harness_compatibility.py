"""AI #79: CLI configuration round-trip across rejected harness changes, without a driver."""

import json
import subprocess
from unittest.mock import Mock

import pytest

from ai_compose_kit import __main__ as cli
from ai_compose_kit.definition import validate_bundle


@pytest.mark.parametrize("identifier,version", [("pi", "2.5.0"), ("opencode", "2.5.1")])
def test_rejected_switch_preserves_previous_definition(identifier, version, monkeypatch, capsys):
    agent = {
        "description": "Synthetic status summaries",
        "system": "Return one line without using any tools.",
        "mode": "subagent",
        "model": "sample/offline",
        "steps": 3,
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
    }
    native = {"agents": {"ack-status-probe": agent}}
    original = json.dumps(native).encode()
    store = Mock(spec_set=["import_bundle", "get_bundle"])
    store.import_bundle.return_value = "created"
    monkeypatch.setattr(cli, "_require_store", lambda: store)
    monkeypatch.setattr(cli, "_read_file", lambda _: original)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_kw: pytest.fail("unexpected process"))
    assert cli.main(["import-native", "--name", "Status", "--revision", "7", "source.json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "created"}
    bundle = store.import_bundle.call_args.args[0]
    validate_bundle(bundle)
    parsed = json.loads(bundle)
    assert parsed == {
        "schema_version": 1,
        "definition_id": "ack-status-probe",
        "name": "Status",
        "revision": 7,
        "harness": {"id": "opencode", "version": "2.5.0"},
        "native_config": agent,
    }
    store.get_bundle.return_value = bundle
    export = ["export-native", "--id", "ack-status-probe", "--revision", "7"]
    assert cli.main(export) == 0
    before = capsys.readouterr().out
    assert json.loads(before) == native

    parsed["harness"] = {"id": identifier, "version": version}
    monkeypatch.setattr(cli, "_read_file", lambda _: json.dumps(parsed).encode())
    assert cli.main(["validate", "candidate.json"]) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert json.loads(result.err) == {"error": "UNSUPPORTED_VERSION"}
    store.import_bundle.assert_called_once_with(bundle)
    assert cli.main(export) == 0
    store.get_bundle.assert_called_with("ack-status-probe", 7)
    assert capsys.readouterr().out == before
