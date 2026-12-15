"""AI-F23 synthetic native lane (A1-A3): real pinned OpenCode V2.5.0 inside verified containment.

Opt-in and refuse-only (see ``conftest.py`` and ``README.md``). Every entry point produces a
literal expected-vs-observed record through ``native_harness.lane`` and asserts it in full;
nothing is inferred from an exit code alone. Checks are mapped to T06/T07 of the test design
and to the "Native lane status" rows A1, A2, A3. No OpenCode execution was performed on the
authoring node; this module has not been run there and is not claimed as observed.
"""

import json

import pytest
from native_harness import lane

pytestmark = pytest.mark.native_lane


def assert_record(record: lane.CheckRecord) -> None:
    differences = record.differences()
    assert not differences, (
        f"{record.check} differs (expected, observed):\n"
        f"{json.dumps(differences, indent=2, sort_keys=True, default=str)}"
    )


# --- A1: standalone lease and ambient negative controls -----------------------


def test_a1_pinned_version_inside_containment(native):
    assert_record(native.a1_pinned_version_inside_containment())


def test_a1_standalone_lease(native):
    assert_record(native.a1_standalone_lease())


def test_a1_distinct_lease_per_session(native):
    assert_record(native.a1_distinct_lease_per_session())


def test_a1_ambient_negative_controls(native, monkeypatch):
    monkeypatch.setenv(lane.ENV_SENTINEL_KEY, lane.ENV_SENTINEL_TOKEN)
    assert_record(native.a1_ambient_negative_controls())


# --- A2: deterministic loopback provider, two sessions, failure, tool denial ---


def test_a2_deterministic_provider_two_sessions(native):
    assert_record(native.a2_deterministic_provider_two_sessions())


def test_a2_native_failure_no_fallback(native):
    assert_record(native.a2_native_failure_no_fallback())


def test_a2_tool_denial_zero_effect(native):
    assert_record(native.a2_tool_denial_zero_effect())


# --- A3: timeout, cancel, cleanup, bounded output -----------------------------


def test_a3_timeout_slow_provider(native):
    assert_record(native.a3_timeout_slow_provider())


def test_a3_cancel_before_run(native):
    assert_record(native.a3_cancel_before_run())


def test_a3_cancel_during_run(native):
    assert_record(native.a3_cancel_during_run())


def test_a3_term_grace_then_exit(native):
    assert_record(native.a3_term_grace_then_exit())


def test_a3_forced_escalation_after_ignored_term(native):
    assert_record(native.a3_forced_escalation_after_ignored_term())


def test_a3_output_flood_bounded(native):
    assert_record(native.a3_output_flood_bounded())


def test_a3_result_text_cap_exceeded(native):
    assert_record(native.a3_result_text_cap_exceeded())


def test_a3_cleanup_after_startup_failure(native):
    assert_record(native.a3_cleanup_after_startup_failure())
