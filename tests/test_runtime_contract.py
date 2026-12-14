"""AI-F23 Runtime Foundation protected baseline candidate (T01, T02, T04 component lane).

Every behavioral oracle is literal and independently fixed. ``BUNDLE`` is byte-identical
to the Product Lead candidate in #17 comment 7692953201 and is already canonical, so
``DIGEST`` is verified against the real F16 parser at collection time, never computed
by the runtime implementation. The ``execute``/``cancelled`` arguments are a
component-only internal process seam for fault injection; they are not a production
caller injection surface and confer no security.

Native integration lanes (T03, T05, T06, T07) are separate. Nothing here spawns the
harness. Expected state before Design Ready approval: every ``test_t*`` case is a
behavior Red (``NotImplementedError`` on the named seam); the single ``test_oracle_*``
guard is Green.
"""

import hashlib
import json
import subprocess
import sys

import pytest

from ai_compose_kit import runtime
from ai_compose_kit.definition import parse_and_validate_bundle

MARKER = runtime.NOT_IMPLEMENTED
MODEL = "fixture/text"
BUNDLE = (
    b'{"definition_id":"ack-runtime","harness":{"id":"opencode","version":"2.5.0"},'
    b'"name":"Runtime fixture","native_config":{"description":"Synthetic","mode":"primary",'
    b'"model":"fixture/text","permissions":[{"action":"*","effect":"allow","resource":"*"}],'
    b'"system":"Return fixture text."},"revision":1,"schema_version":1}\n'
)
DIGEST = "80789bb0a20e682424b9379b25cf1bb186ab6543ad95874703457724a7337126"
REQUEST = {
    "schema_version": 1,
    "request_id": "r-01",
    "model": MODEL,
    "prompt": "fixture prompt",
    "timeout_s": 10,
}
AUTHORITY = {"model": MODEL, "synthetic_only": True, "no_tools": True}
OBSERVED = {
    "session_id": "s-01",
    "terminal": "succeeded",
    "exit_code": 0,
    "output": "fixture answer",
    "cleanup": "verified",
    "usage": None,
}


class Harness:
    """Component-only process seam recording every spawn and returning a scripted observation."""

    def __init__(self, observation=None):
        self.observation = dict(OBSERVED if observation is None else observation)
        self.calls: list[dict] = []

    def execute(self, **kwargs):
        self.calls.append(kwargs)
        return dict(self.observation)


def invoke(*, bundle=BUNDLE, request=None, authority=AUTHORITY, cancelled=False, observation=None):
    harness = Harness(observation)
    result = runtime.run(
        bundle,
        dict(REQUEST if request is None else request),
        authority,
        execute=harness.execute,
        cancelled=lambda: cancelled,
    )
    result["_spawns"] = len(harness.calls)
    result["_spawn"] = harness.calls[0] if harness.calls else None
    return result


def rejected(code, **kwargs):
    """Assert a preflight rejection: exact stable code and zero native spawn."""
    out = invoke(**kwargs)
    assert (out["status"], out["error"]) == ("rejected", code)
    assert out["_spawns"] == 0
    assert "output" not in out


# --- oracle guard (Green) --------------------------------------------------


def test_oracle_bundle_is_canonical_under_real_f16_parser():
    _, canonical = parse_and_validate_bundle(BUNDLE)
    assert canonical == BUNDLE
    assert hashlib.sha256(canonical).hexdigest() == DIGEST


# --- T01 input contract ----------------------------------------------------


def test_t01_success_shape_and_definition_digest():
    out = invoke()
    assert out["status"] == "succeeded"
    assert out["output"] == "fixture answer"
    assert out["request_id"] == "r-01"
    assert out["definition_digest"] == DIGEST
    assert out["definition_id"] == "ack-runtime"
    assert out["definition_revision"] == 1
    assert out["session_id"] == "s-01"
    assert out["cleanup"] == "verified"
    assert out["usage"] is None
    assert out["_spawns"] == 1
    assert out["_spawn"]["no_tools"] is True


def test_t01_invalid_bundle_is_rejected_before_spawn():
    rejected("INVALID_INPUT", bundle=b"{}")


def test_t01_unsupported_harness_version_is_rejected_before_spawn():
    rejected("UNSUPPORTED_VERSION", bundle=BUNDLE.replace(b'"version":"2.5.0"', b'"version":"2.6.0"'))


@pytest.mark.parametrize(
    "label, patch",
    [
        ("bool_timeout", {"timeout_s": True}),
        ("timeout_zero", {"timeout_s": 0}),
        ("timeout_over_120", {"timeout_s": 121}),
        ("timeout_float", {"timeout_s": 10.0}),
        ("overlong_prompt", {"prompt": "x" * 65537}),
        ("blank_prompt", {"prompt": "  "}),
        ("blank_request_id", {"request_id": ""}),
        ("overlong_request_id", {"request_id": "r" * 129}),
        ("unknown_field", {"extra": 1}),
        ("schema_version_two", {"schema_version": 2}),
        ("schema_version_bool", {"schema_version": True}),
        ("model_object_not_string", {"model": {"providerID": "fixture"}}),
    ],
)
def test_t01_closed_request_rejects(label, patch):
    rejected("INVALID_INPUT", request={**REQUEST, **patch})


def test_t01_hard_budget_is_unsupported_policy():
    rejected("UNSUPPORTED_POLICY", request={**REQUEST, "hard_token_limit": 1})


def test_t01_no_implicit_model_selection():
    request = {k: v for k, v in REQUEST.items() if k != "model"}
    rejected("INVALID_INPUT", request=request)


def test_t01_bundle_bytes_not_mutated():
    before = bytes(BUNDLE)
    invoke()
    assert BUNDLE == before


# --- T02 binding and authorization ----------------------------------------


def test_t02_no_authority_rejected():
    rejected("UNAUTHORIZED", authority=None)


def test_t02_model_mismatch_rejected():
    rejected("UNAUTHORIZED", request={**REQUEST, "model": "other/model"})


def test_t02_authority_model_must_match_bundle_model():
    rejected("UNAUTHORIZED", authority={**AUTHORITY, "model": "other/model"})


def test_t02_disabled_profile_rejected():
    document = json.loads(BUNDLE)
    document["native_config"]["disabled"] = True
    rejected("UNAUTHORIZED", bundle=json.dumps(document).encode())


def test_t02_subagent_only_profile_rejected():
    document = json.loads(BUNDLE)
    document["native_config"]["mode"] = "subagent"
    rejected("UNAUTHORIZED", bundle=json.dumps(document).encode())


def test_t02_stored_allow_never_grants_effective_authority():
    """Bundle allows ``*``; effective spawn must still carry no-tools policy."""
    out = invoke()
    assert out["_spawn"]["no_tools"] is True
    assert out["_spawn"]["allow_tools"] is False


def test_t02_credential_canary_absent_from_result_and_spawn_record():
    out = invoke(authority={**AUTHORITY, "credential": "SENTINEL-CREDENTIAL"})
    assert "SENTINEL-CREDENTIAL" not in json.dumps(out)
    assert "SENTINEL-CREDENTIAL" not in json.dumps(out["_spawn"])


# --- T04 result and terminal evidence -------------------------------------


def test_t04_pre_cancel_is_rejected_without_spawn():
    rejected("CANCELLED", cancelled=True)


def test_t04_uncertain_cleanup_is_failure_without_output():
    out = invoke(observation={**OBSERVED, "cleanup": "unverified"})
    assert (out["status"], out["error"]) == ("failed", "CLEANUP_FAILED")
    assert "output" not in out


def test_t04_native_error_is_failure_without_output():
    out = invoke(observation={**OBSERVED, "terminal": "failed", "exit_code": 1})
    assert (out["status"], out["error"]) == ("failed", "HARNESS_FAILED")
    assert "output" not in out


def test_t04_zero_exit_without_terminal_evidence_is_not_success():
    out = invoke(observation={**OBSERVED, "terminal": None})
    assert out["status"] != "succeeded"
    assert "output" not in out


def test_t04_foreign_session_is_protocol_failure():
    out = invoke(observation={**OBSERVED, "session_id": "s-other"})
    assert (out["status"], out["error"]) == ("failed", "HARNESS_PROTOCOL")
    assert "output" not in out


@pytest.mark.parametrize(
    "label, patch, code",
    [
        ("unknown_terminal", {"terminal": "bogus"}, "HARNESS_PROTOCOL"),
        ("malformed_event", {"terminal": "succeeded", "events": ["{not json"]}, "HARNESS_PROTOCOL"),
        ("output_over_cap", {"output": "y" * (256 * 1024 + 1)}, "OUTPUT_LIMIT"),
        ("empty_output_on_success", {"output": ""}, "HARNESS_PROTOCOL"),
    ],
)
def test_t04_adverse_native_evidence_never_succeeds(label, patch, code):
    out = invoke(observation={**OBSERVED, **patch})
    assert (out["status"], out["error"]) == ("failed", code)
    assert "output" not in out


# --- CLI composition -------------------------------------------------------


def test_cli_run_emits_single_bounded_json_and_sanitized_errors():
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ai_compose_kit",
            "run",
            "--bundle",
            "-",
            "--model",
            MODEL,
            "--timeout-s",
            "10",
        ],
        input=b"fixture prompt",
        capture_output=True,
        timeout=30,
        check=False,
    )
    # Preflight rejection (stdin is a prompt, not a bundle) -> frozen exit 2 and a single sanitized JSON result.
    # The behavioral oracle is the JSON result document: the F16 USAGE path emits none, so this is a
    # behavior Red on the seam, not a fixture/parse error.
    assert proc.stdout.strip().startswith(b"{"), "run command must emit one bounded JSON result"
    assert proc.returncode == 2
    body = json.loads(proc.stdout)
    assert body["status"] == "rejected"
    assert body["error"] == "INVALID_INPUT"
    assert "fixture prompt" not in proc.stderr.decode()
