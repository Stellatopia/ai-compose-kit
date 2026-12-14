"""Observability protected baseline candidate (Work Package T).

Every oracle is literal and fixed from the fixture file and the test design. The seam
raises ``NotImplementedError`` carrying a named marker, so before implementation every
``test_o*`` case is a behavior Red, never an import or fixture error. The events are a
synthetic fixture and are not evidence of native correlation.
"""

import json
import re
from pathlib import Path

import pytest

from ai_compose_kit import telemetry
from ai_compose_kit.errors import DefinitionError

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "specs" / "observability" / "fixtures" / "trace.json").read_text(
        encoding="utf-8"
    )
)
SCOPE = tuple(FIXTURE["scope"])
FOREIGN = ("app", "owner-y")
OTHER_APP = ("other-app", "owner-x")
ROOT, MODEL, TOOL, RUN = FIXTURE["root"], FIXTURE["model"], FIXTURE["tool"], FIXTURE["run_id"]
CANARY = FIXTURE["canary"]


def store():
    return telemetry.TraceStore(SCOPE)


def loaded():
    trace = store()
    assert [trace.ingest(event, scope=SCOPE) for event in (ROOT, MODEL, TOOL)] == ["inserted"] * 3
    return trace


def code_of(callable_, code):
    with pytest.raises(DefinitionError) as raised:
        callable_()
    assert raised.value.code == code
    assert CANARY not in str(raised.value)


def altered(event, **patch):
    return {**event, **patch}


# --- oracle guards (Green) -------------------------------------------------


def test_oracle_fixture_digests_are_canonical_sha256_hex():
    for event in (ROOT, MODEL, TOOL):
        assert re.fullmatch(r"[0-9a-f]{64}", event["definition_digest"])


def test_oracle_seam_is_a_named_rejecting_seam():
    with pytest.raises(NotImplementedError, match=re.escape(telemetry.NOT_IMPLEMENTED)):
        telemetry.TraceStore(SCOPE)


# --- O-04/O-05 ingest, query, summary --------------------------------------


def test_o04_ingest_query_and_summary_match_literal_fixture():
    trace = loaded()
    assert trace.query(RUN, scope=SCOPE) == [ROOT, MODEL, TOOL]
    assert trace.summarize(RUN, scope=SCOPE) == FIXTURE["expected_summary"]


def test_o05_known_zero_is_not_unknown_and_unknown_cost_is_null():
    summary = loaded().summarize(RUN, scope=SCOPE)
    assert summary["input_tokens"] == 0 and summary["input_tokens"] is not None
    assert summary["output_tokens"] is None and summary["cost"] is None
    assert summary["elapsed_ms"] == 200  # latency exact, from the root


def test_o05_run_without_model_event_has_unknown_token_totals():
    trace = store()
    trace.ingest(ROOT, scope=SCOPE)
    trace.ingest(TOOL, scope=SCOPE)
    summary = trace.summarize(RUN, scope=SCOPE)
    assert (summary["model_calls"], summary["tool_calls"]) == (0, 1)
    assert summary["input_tokens"] is None and summary["output_tokens"] is None


def test_o05_any_unknown_token_count_makes_the_total_unknown():
    trace = loaded()
    known = altered(
        MODEL,
        event_id="M2",
        usage={"input_tokens": 5, "output_tokens": 7, "source": "native"},
    )
    assert trace.ingest(known, scope=SCOPE) == "inserted"
    summary = trace.summarize(RUN, scope=SCOPE)
    assert summary["model_calls"] == 2
    assert summary["input_tokens"] == 5  # 0 + 5: both known
    assert summary["output_tokens"] is None  # M is unknown, so the total is unknown


def test_o05_counts_cover_model_events_only():
    tool_with_usage = altered(
        TOOL, event_id="T2", usage={"input_tokens": 100, "output_tokens": 100, "source": "native"}
    )
    trace = loaded()
    trace.ingest(tool_with_usage, scope=SCOPE)
    summary = trace.summarize(RUN, scope=SCOPE)
    assert summary["input_tokens"] == 0 and summary["model_calls"] == 1 and summary["tool_calls"] == 2


def test_o04_repeated_exact_event_is_idempotent():
    trace = loaded()
    assert trace.ingest(MODEL, scope=SCOPE) == "unchanged"
    assert [event["event_id"] for event in trace.query(RUN, scope=SCOPE)] == ["R-root", "M", "T"]


def test_o04_conflicting_duplicate_is_rejected_and_leaves_the_record():
    trace = loaded()
    code_of(lambda: trace.ingest(altered(MODEL, elapsed_ms=1), scope=SCOPE), "INVALID_INPUT")
    assert trace.query(RUN, scope=SCOPE) == [ROOT, MODEL, TOOL]


# --- O-03 correlation ------------------------------------------------------


def test_o03_second_root_for_a_run_is_rejected():
    trace = loaded()
    code_of(lambda: trace.ingest(altered(ROOT, event_id="R-root-2"), scope=SCOPE), "INVALID_INPUT")
    assert [event["kind"] for event in trace.query(RUN, scope=SCOPE)] == ["run", "model", "tool"]


def test_o03_orphan_child_is_rejected_and_nothing_is_stored():
    trace = store()
    code_of(lambda: trace.ingest(MODEL, scope=SCOPE), "INVALID_INPUT")
    code_of(lambda: trace.query(RUN, scope=SCOPE), "UNAUTHORIZED")  # nothing exists for this run


def test_o03_child_of_a_child_is_rejected():
    trace = loaded()
    code_of(lambda: trace.ingest(altered(TOOL, event_id="T2", parent_id="M"), scope=SCOPE), "INVALID_INPUT")


@pytest.mark.parametrize(
    "label, patch", [("other_run", {"run_id": "R2"}), ("other_digest", {"definition_digest": "0" * 64})]
)
def test_o03_child_must_share_root_run_and_digest(label, patch):
    trace = loaded()
    code_of(lambda: trace.ingest(altered(TOOL, event_id="T2", **patch), scope=SCOPE), "INVALID_INPUT")


def test_o03_root_with_a_parent_is_rejected():
    trace = store()
    code_of(lambda: trace.ingest(altered(ROOT, parent_id="M"), scope=SCOPE), "INVALID_INPUT")


# --- O-02 closed event -----------------------------------------------------


@pytest.mark.parametrize(
    "label, patch",
    [("prompt", {"prompt": "x"}), ("stderr", {"stderr": "x"}), ("owner", {"owner": "owner-y"})],
)
def test_o02_unknown_fields_are_rejected(label, patch):
    trace = store()
    code_of(lambda: trace.ingest(altered(ROOT, **patch), scope=SCOPE), "INVALID_INPUT")


@pytest.mark.parametrize(
    "label, error",
    [
        ("raw_text", "Error: connection refused for user bob"),
        ("path", "/home/alice/secret"),
        ("canary", CANARY),
        ("lowercase", "failed"),
        ("empty", ""),
        ("object", {"code": "RUN_FAILED"}),
    ],
)
def test_o02_error_must_be_a_stable_code(label, error):
    code_of(lambda: store().ingest(altered(ROOT, error=error), scope=SCOPE), "INVALID_INPUT")


@pytest.mark.parametrize("label, error", [("tool_denied", "TOOL_DENIED"), ("numbered", "RUN_FAILED_2")])
def test_o02_stable_error_codes_are_accepted(label, error):
    # a root of its own run, so the accepted code is the only thing under test
    root = altered(ROOT, event_id=f"R-{label}", run_id=f"R-{label}", error=error)
    assert store().ingest(root, scope=SCOPE) == "inserted"


@pytest.mark.parametrize(
    "label, usage",
    [
        ("negative", {"input_tokens": -1, "output_tokens": None, "source": "native"}),
        ("bool", {"input_tokens": True, "output_tokens": None, "source": "native"}),
        ("float", {"input_tokens": 1.0, "output_tokens": None, "source": "native"}),
        ("missing_source", {"input_tokens": 1, "output_tokens": None}),
        ("unknown_field", {"input_tokens": 1, "output_tokens": None, "source": "native", "cost": 1}),
    ],
)
def test_o02_malformed_usage_is_rejected(label, usage):
    code_of(lambda: store().ingest(altered(ROOT, usage=usage), scope=SCOPE), "INVALID_INPUT")


def test_o02_null_or_known_usage_is_accepted():
    trace = store()
    assert trace.ingest(altered(ROOT, usage=None), scope=SCOPE) == "inserted"
    both_unknown = {"input_tokens": None, "output_tokens": None, "source": "unavailable"}
    assert trace.ingest(altered(MODEL, usage=both_unknown), scope=SCOPE) == "inserted"


@pytest.mark.parametrize(
    "label, cost",
    [
        ("negative", {"amount": "-1.00", "currency": "USD", "source": "provider"}),
        ("not_decimal", {"amount": "1,00", "currency": "USD", "source": "provider"}),
        ("numeric", {"amount": 1.5, "currency": "USD", "source": "provider"}),
        ("lowercase_currency", {"amount": "1.50", "currency": "usd", "source": "provider"}),
        ("four_letters", {"amount": "1.50", "currency": "USDX", "source": "provider"}),
    ],
)
def test_o02_malformed_cost_is_rejected(label, cost):
    code_of(lambda: store().ingest(altered(ROOT, cost=cost), scope=SCOPE), "INVALID_INPUT")


def test_o02_exact_cost_is_accepted():
    cost = {"amount": "0.0125", "currency": "USD", "source": "provider"}
    assert store().ingest(altered(ROOT, cost=cost), scope=SCOPE) == "inserted"


@pytest.mark.parametrize(
    "label, patch",
    [
        ("status_unknown", {"status": "error"}),
        ("elapsed_negative", {"elapsed_ms": -1}),
        ("elapsed_float", {"elapsed_ms": 1.0}),
        ("schema_two", {"schema_version": 2}),
        ("schema_bool", {"schema_version": True}),
        ("digest_short", {"definition_digest": "abc"}),
        ("digest_upper", {"definition_digest": "A" * 64}),
        ("kind_unknown", {"kind": "session"}),
        ("blank_event_id", {"event_id": ""}),
    ],
)
def test_o02_malformed_envelope_is_rejected(label, patch):
    code_of(lambda: store().ingest(altered(ROOT, **patch), scope=SCOPE), "INVALID_INPUT")


# --- O-01/O-05 scope -------------------------------------------------------


@pytest.mark.parametrize("label, scope", [("other_owner", FOREIGN), ("other_app", OTHER_APP)])
def test_o01_foreign_scope_cannot_ingest_query_or_summarize(label, scope):
    trace = loaded()
    code_of(lambda: trace.ingest(altered(TOOL, event_id="T2"), scope=scope), "UNAUTHORIZED")
    code_of(lambda: trace.query(RUN, scope=scope), "UNAUTHORIZED")
    code_of(lambda: trace.summarize(RUN, scope=scope), "UNAUTHORIZED")
    assert len(trace.query(RUN, scope=SCOPE)) == 3


def test_o05_unknown_run_and_foreign_scope_are_indistinguishable():
    trace = loaded()
    for call in (lambda: trace.query("no-such-run", scope=SCOPE), lambda: trace.query(RUN, scope=FOREIGN)):
        with pytest.raises(DefinitionError) as raised:
            call()
        assert raised.value.code == "UNAUTHORIZED" and str(raised.value) == "UNAUTHORIZED"


# --- O-06 export -----------------------------------------------------------


def test_o06_export_is_canonical_scoped_ordered_and_stable():
    trace = loaded()
    expected = "".join(
        json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n" for event in (ROOT, MODEL, TOOL)
    )
    assert trace.export() == expected
    assert trace.export() == expected
    assert "owner-y" not in trace.export()


def test_o06_export_contains_nothing_from_a_refused_or_foreign_event():
    trace = loaded()
    with pytest.raises(DefinitionError):
        trace.ingest(altered(TOOL, event_id="T2"), scope=FOREIGN)
    assert [json.loads(line)["event_id"] for line in trace.export().splitlines()] == ["R-root", "M", "T"]
