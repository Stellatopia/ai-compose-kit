"""Opt-in collection for the AI-F23 synthetic native lane.

The lane runs only when ``AICOMPOSEKIT_TEST_NATIVE_LANE=1`` is set on an authorized node that
holds the approved containment facility and the pinned OpenCode 2.5.0 binary. Everywhere else
every entry point is skipped with the unmet precondition named. A refused precondition is a
skip carrying its stable code: never a degraded run, never a vacuous pass.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from native_harness import lane, preconditions
from native_harness.profile import NativeProfile

OPT_IN = "AICOMPOSEKIT_TEST_NATIVE_LANE"
PROFILE = "AICOMPOSEKIT_NATIVE_PROFILE"
RUN_ROOT = "AICOMPOSEKIT_NATIVE_RUN_ROOT"
EVIDENCE = "AICOMPOSEKIT_TEST_NATIVE_EVIDENCE"
NOT_OPTED_IN = (
    f"native lane not opted in: {OPT_IN}=1 is not set "
    "(authorized node with the approved containment facility and the pinned binary only)"
)
_evidence_path: Path | None = None


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "native_lane: real pinned OpenCode V2.5.0 inside verified containment (opt-in; refuses rather than degrades)",
    )


@pytest.fixture(scope="session")
def verified_lane():
    """Verify every precondition once per session, or skip naming the one that was not met."""
    if os.environ.get(OPT_IN) != "1":
        pytest.skip(NOT_OPTED_IN)
    try:
        profile = NativeProfile.load(os.environ.get(PROFILE))
        return preconditions.verify(profile, opt_in=os.environ.get(OPT_IN), run_root=os.environ.get(RUN_ROOT))
    except preconditions.PreconditionFailure as failure:
        pytest.skip(f"native lane refused: {failure.code}: {failure.detail}")


@pytest.fixture(scope="session")
def evidence_path(tmp_path_factory) -> Path:
    global _evidence_path
    if os.environ.get(EVIDENCE):
        path = Path(os.environ[EVIDENCE])
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        path = tmp_path_factory.mktemp("native-lane") / "records.json"
    _evidence_path = path
    return path


@pytest.fixture(scope="module")
def native(verified_lane, evidence_path) -> lane.NativeLane:
    return lane.NativeLane(verified_lane)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if _evidence_path is not None and lane.RECORDS:
        document = {
            "lane": "AI-F23 synthetic native lane (A1-A3)",
            "records": [record.as_dict() for record in lane.RECORDS],
            "matches": sum(1 for record in lane.RECORDS if not record.differences()),
            "total": len(lane.RECORDS),
        }
        _evidence_path.write_text(
            json.dumps(document, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
        )
