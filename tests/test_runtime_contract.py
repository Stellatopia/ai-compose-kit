"""AI-F23 Runtime Foundation protected baseline candidate (T01, T02, T04, F26-01 component lane).

Every behavioral oracle is literal and independently fixed. ``BUNDLE`` is byte-identical
to the Product Lead candidate in #17 comment 7692953201 and is already canonical, so
``DIGEST`` is verified against the real F16 parser at run time, never computed by the
runtime implementation.

Authority boundary (Lead review R01): the public ``run`` takes no execution callback
and no proof booleans. Cases drive the component through the module-private
``_run_with_driver`` seam with a scripted driver and an authority built by the
module-private ``_trusted_authority`` factory; the spawn record is read from the test's
own driver, separately from the public result. Nothing here spawns the harness and
nothing here is evidence of isolation or of native behaviour. Observations are the
normalized admission/terminal form of R03; no case labels an invented native event.

Expected state before Design Ready approval: every ``test_t*`` and ``test_cli_*`` case
is a behavior Red (``NotImplementedError`` on the named seam, or a CLI convention the
existing F16 command set does not yet meet); the single ``test_oracle_*`` guard is Green.
"""

import hashlib
import inspect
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
BINDING = "synthetic-fixture-binding"
SESSION = "s-01"
CANARY = "SENTINEL-CREDENTIAL"


def observed(**patch):
    """One normalized driver observation of a clean contained run, altered by ``patch``."""
    base = {
        "admitted_session_id": SESSION,
        "event_session_ids": (SESSION,),
        "terminal": "succeeded",
        "exit_code": 0,
        "output": "fixture answer",
        "streamed_bytes": 14,
        "cleanup": "verified",
        "usage": None,
        "failure": None,
    }
    return runtime.DriverObservation(**{**base, **patch})


class Harness:
    """Component-only scripted driver: records every execution and returns one observation."""

    def __init__(self, observation=None):
        self.observation = observed() if observation is None else observation
        self.calls: list[dict] = []

    def execute(self, **kwargs):
        self.calls.append(kwargs)
        return self.observation


def invoke(
    *, bundle=BUNDLE, request=None, authority=None, cancelled=False, observation=None, credential=None
):
    harness = Harness(observation)
    authority = authority or runtime._trusted_authority(
        model=MODEL, binding_id=BINDING, driver=harness, credential=credential
    )
    result = dict(
        runtime._run_with_driver(
            bundle,
            dict(REQUEST if request is None else request),
            authority,
            harness,
            cancellation=lambda: cancelled,
        )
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


# --- authority boundary (R01) ---------------------------------------------


def test_r01_public_run_has_no_execution_callback_or_proof_booleans():
    """The public signature is frozen: bundle, request, authority, keyword cancellation only."""
    parameters = list(inspect.signature(runtime.run).parameters)
    assert parameters == ["bundle", "request", "authority", "cancellation"]
    keyword_only = inspect.signature(runtime.run).parameters["cancellation"].kind
    assert keyword_only is inspect.Parameter.KEYWORD_ONLY
    assert "execute" not in parameters and "cancelled" not in parameters
    with pytest.raises(NotImplementedError, match=MARKER):
        runtime.run(
            BUNDLE, REQUEST, runtime._trusted_authority(model=MODEL, binding_id=BINDING, driver=Harness())
        )


def test_r01_authority_is_built_only_by_the_trusted_factory():
    """A caller cannot assemble an authority, so no request field can become one."""
    with pytest.raises(TypeError):
        runtime.RuntimeAuthority(model=MODEL, binding_id=BINDING, driver=Harness(), credential=CANARY)
    with pytest.raises(ValueError):
        runtime._trusted_authority(model=MODEL, binding_id=BINDING, driver=None)


def test_r01_authority_repr_and_uncontained_driver_never_leak_the_canary():
    authority = runtime._trusted_authority(
        model=MODEL, binding_id=BINDING, driver=Harness(), credential=CANARY
    )
    assert CANARY not in repr(authority)


def test_r01_synthetic_canary_reaches_only_the_driver():
    """The canary is runtime-only: present to the driver, absent from result and spawn record."""
    harness = Harness()
    authority = runtime._trusted_authority(model=MODEL, binding_id=BINDING, driver=harness, credential=CANARY)
    result = runtime._run_with_driver(BUNDLE, dict(REQUEST), authority, harness)
    assert CANARY not in json.dumps(result)
    assert CANARY not in json.dumps(harness.calls, default=str)


def test_r01_request_cannot_select_endpoint_executable_config_env_or_credentials():
    """Every such key is a closed-request violation refused before any spawn."""
    for key in ("endpoint", "executable", "config", "env", "credentials", "binding", "driver"):
        rejected("INVALID_INPUT", request={**REQUEST, key: "x"})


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
    assert out["session_id"] == SESSION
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
        ("prompt_lone_surrogate", {"prompt": "bad \ud800 text"}),
        ("request_id_lone_surrogate", {"request_id": "bad \udfff"}),
    ],
)
def test_t01_closed_request_rejects(label, patch):
    rejected("INVALID_INPUT", request={**REQUEST, **patch})


@pytest.mark.parametrize(
    "label, prompt", [("multibyte_exact_65536_bytes", "é" * 32768), ("ascii_exact_65536_bytes", "a" * 65536)]
)
def test_t01_prompt_bound_counts_utf8_bytes_not_characters(label, prompt):
    """The 65536 bound is on UTF-8 bytes: the exact boundary is admitted (one spawn)."""
    out = invoke(request={**REQUEST, "prompt": prompt})
    assert out["_spawns"] == 1


def test_t01_multibyte_prompt_one_byte_over_is_rejected():
    rejected("INVALID_INPUT", request={**REQUEST, "prompt": "é" * 32768 + "x"})


@pytest.mark.parametrize("label, value", [("int", 1), ("null", None)])
@pytest.mark.parametrize("limit", ["hard_token_limit", "hard_cost_limit"])
def test_t01_hard_budget_is_refused_by_presence_even_null(label, value, limit):
    rejected("UNSUPPORTED_POLICY", request={**REQUEST, limit: value})


def test_t01_no_implicit_model_selection():
    request = {k: v for k, v in REQUEST.items() if k != "model"}
    rejected("INVALID_INPUT", request=request)


def test_t01_bundle_bytes_not_mutated():
    before = bytes(BUNDLE)
    invoke()
    assert BUNDLE == before


# --- T02 binding and authorization ----------------------------------------


def test_t02_no_authority_rejected():
    out = runtime._run_with_driver(BUNDLE, dict(REQUEST), None, Harness(), cancellation=lambda: False)
    assert (out["status"], out["error"]) == ("rejected", "UNAUTHORIZED")


def test_t02_authority_of_another_type_is_rejected():
    """A bare mapping is not an authority, whatever it claims."""
    out = runtime._run_with_driver(
        BUNDLE, dict(REQUEST), {"model": MODEL, "binding_id": BINDING, "contained": True}, Harness()
    )
    assert (out["status"], out["error"]) == ("rejected", "UNAUTHORIZED")


def test_t02_model_mismatch_rejected():
    rejected("UNAUTHORIZED", request={**REQUEST, "model": "other/model"})


def test_t02_authority_model_must_match_bundle_model():
    rejected(
        "UNAUTHORIZED",
        authority=runtime._trusted_authority(model="other/model", binding_id=BINDING, driver=Harness()),
    )


def test_t02_authority_model_must_match_request_model():
    """All three — request, bundle, authority — are the same exact parsed tuple."""
    rejected(
        "UNAUTHORIZED",
        request={**REQUEST, "model": "fixture/text#low"},
        authority=runtime._trusted_authority(model=MODEL, binding_id=BINDING, driver=Harness()),
    )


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
    out = invoke(credential=CANARY)
    assert CANARY not in json.dumps(out)
    assert CANARY not in json.dumps(out["_spawn"])


# --- T04 result and terminal evidence -------------------------------------


def test_t04_pre_cancel_is_rejected_without_spawn():
    rejected("CANCELLED", cancelled=True)


@pytest.mark.parametrize("label, cleanup", [("unverified", "unverified"), ("failed", "failed")])
def test_t04_uncertain_cleanup_is_failure_without_output(label, cleanup):
    out = invoke(observation=observed(cleanup=cleanup))
    assert (out["status"], out["error"]) == ("failed", "CLEANUP_FAILED")
    assert "output" not in out


def test_t04_cleanup_failure_reports_the_earlier_cause_sanitized():
    """A failed cleanup after a failed run keeps that cause; no late success; no raw text."""
    out = invoke(
        observation=observed(
            terminal="failed",
            exit_code=1,
            cleanup="failed",
            failure="HARNESS_FAILED: native stderr PRIVATE-STDERR",
        )
    )
    assert (out["status"], out["error"]) == ("failed", "CLEANUP_FAILED")
    assert out["cause"] == "HARNESS_FAILED"
    assert "PRIVATE-STDERR" not in json.dumps(out)
    assert "output" not in out


@pytest.mark.parametrize("label, exit_code", [("exit_one", 1), ("exit_none", None)])
def test_t04_nonzero_or_unknown_exit_with_nominal_success_is_failure(label, exit_code):
    """A nominal success terminal with a nonzero (or unknown) exit is never success."""
    out = invoke(observation=observed(terminal="succeeded", exit_code=exit_code))
    assert (out["status"], out["error"]) == ("failed", "HARNESS_FAILED")
    assert "output" not in out


def test_t04_zero_exit_without_terminal_is_protocol_failure():
    out = invoke(observation=observed(terminal=None))
    assert (out["status"], out["error"]) == ("failed", "HARNESS_PROTOCOL")
    assert "output" not in out


def test_t04_foreign_session_is_protocol_failure():
    """The events name a session other than the one the driver admitted."""
    out = invoke(observation=observed(event_session_ids=("s-other",)))
    assert (out["status"], out["error"]) == ("failed", "HARNESS_PROTOCOL")
    assert "output" not in out


def test_t04_mixed_session_events_are_protocol_failure():
    out = invoke(observation=observed(event_session_ids=(SESSION, "s-other")))
    assert (out["status"], out["error"]) == ("failed", "HARNESS_PROTOCOL")


def test_t04_terminal_without_any_session_event_is_protocol_failure():
    out = invoke(observation=observed(event_session_ids=()))
    assert (out["status"], out["error"]) == ("failed", "HARNESS_PROTOCOL")


def test_t04_success_reports_the_admitted_session():
    out = invoke(observation=observed(event_session_ids=(SESSION, SESSION, SESSION)))
    assert out["status"] == "succeeded" and out["session_id"] == SESSION


@pytest.mark.parametrize(
    "label, patch, code",
    [
        ("unknown_terminal", {"terminal": "bogus"}, "HARNESS_PROTOCOL"),
        ("unparseable_terminal", {"terminal": "unparseable"}, "HARNESS_PROTOCOL"),
        ("result_text_over_cap", {"output": "y" * (256 * 1024 + 1)}, "OUTPUT_LIMIT"),
        ("native_output_over_cap", {"streamed_bytes": 2 * 1024 * 1024 + 1}, "OUTPUT_LIMIT"),
        ("empty_output_on_success", {"output": ""}, "HARNESS_PROTOCOL"),
    ],
)
def test_t04_adverse_native_evidence_never_succeeds(label, patch, code):
    out = invoke(observation=observed(**patch))
    assert (out["status"], out["error"]) == ("failed", code)
    assert "output" not in out


def test_t04_exact_caps_are_not_exceeded():
    """256 KiB of result text and 2 MiB of streamed output are inside the bounds."""
    out = invoke(observation=observed(output="y" * (256 * 1024), streamed_bytes=2 * 1024 * 1024))
    assert out["status"] == "succeeded"


# --- F26-01 CLI (R02) ------------------------------------------------------


def cli(*arguments, prompt=b"fixture prompt"):
    return subprocess.run(
        [sys.executable, "-m", "ai_compose_kit", *arguments],
        input=prompt,
        capture_output=True,
        timeout=30,
        check=False,
    )


def cli_error(proc, code):
    """Preflight convention: nothing on stdout, exactly one sanitized JSON error on stderr."""
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert proc.stdout == b""
    lines = [line for line in proc.stderr.splitlines() if line.strip()]
    assert len(lines) == 1, proc.stderr
    assert json.loads(lines[0]) == {"error": code}


@pytest.fixture
def bundle_file(tmp_path):
    path = tmp_path / "bundle.json"
    path.write_bytes(BUNDLE)
    return str(path)


def test_cli_run_refuses_stdin_bundle_placeholder(bundle_file):
    """``--bundle -`` is usage, exit 2, on stderr; nothing on stdout."""
    proc = cli("run", "--bundle", "-", "--request-id", "r-01", "--model", MODEL, "--timeout-s", "10")
    assert proc.returncode == 2
    assert proc.stdout == b""


def test_cli_run_requires_request_id_model_and_timeout(bundle_file):
    for arguments in (
        ("run", "--bundle", bundle_file),
        ("run", "--bundle", bundle_file, "--request-id", "r-01"),
        ("run", "--bundle", bundle_file, "--request-id", "r-01", "--model", MODEL),
    ):
        proc = cli(*arguments)
        assert proc.returncode == 2 and proc.stdout == b"", (arguments, proc.stdout)


def test_cli_run_rejects_a_prompt_that_is_not_utf8(bundle_file):
    proc = cli(
        "run",
        "--bundle",
        bundle_file,
        "--request-id",
        "r-01",
        "--model",
        MODEL,
        "--timeout-s",
        "10",
        prompt=b"\xff\xfe",
    )
    cli_error(proc, "INVALID_INPUT")


def test_cli_run_preflight_rejection_is_one_sanitized_json_error_on_stderr(bundle_file, tmp_path):
    """A bundle file holding a prompt is invalid input: exit 2, no stdout, prompt never echoed."""
    path = tmp_path / "not-a-bundle.json"
    path.write_bytes(b"fixture prompt")
    proc = cli("run", "--bundle", str(path), "--request-id", "r-01", "--model", MODEL, "--timeout-s", "10")
    cli_error(proc, "INVALID_INPUT")
    assert b"fixture prompt" not in proc.stderr


def test_cli_run_model_mismatch_is_unauthorized(bundle_file):
    proc = cli(
        "run", "--bundle", bundle_file, "--request-id", "r-01", "--model", "other/model", "--timeout-s", "10"
    )
    cli_error(proc, "UNAUTHORIZED")


def test_cli_run_without_a_trusted_binding_is_unauthorized(bundle_file):
    """No ambient binding is discovered: with no operator-selected binding the run is refused."""
    proc = cli("run", "--bundle", bundle_file, "--request-id", "r-01", "--model", MODEL, "--timeout-s", "10")
    cli_error(proc, "UNAUTHORIZED")
