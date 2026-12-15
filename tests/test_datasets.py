"""Reserve item A06: versioned evaluation dataset manifests.

Literal oracle: specs/datasets/fixtures/manifest-v1.json. Digests in the test
are recomputed with hashlib directly, not through the module.
"""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from ai_compose_kit.datasets import (
    check_succession,
    inference_view,
    validate_manifest,
)
from ai_compose_kit.errors import DefinitionError

FIXTURE = Path(__file__).resolve().parents[1] / "specs" / "datasets" / "fixtures"
DOCUMENT = json.loads((FIXTURE / "manifest-v1.json").read_text(encoding="utf-8"))


def encode(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def canonical_digest(cases) -> str:
    text = json.dumps(cases, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_valid_manifest_is_a_frozen_copy_with_an_independently_computed_digest():
    raw = encode(DOCUMENT["manifest"])
    validated = validate_manifest(raw)
    assert validated == DOCUMENT["manifest"]
    assert validated["digest"]["cases_sha256"] == canonical_digest(DOCUMENT["manifest"]["dataset"]["cases"])
    validated["dataset"]["cases"].pop()
    validated["splits"]["eval"].append("c1")
    assert len(DOCUMENT["manifest"]["dataset"]["cases"]) == 5
    assert DOCUMENT["manifest"]["splits"]["eval"] == ["c3", "c4"]


def test_inference_view_never_carries_ground_truth():
    manifest = validate_manifest(encode(DOCUMENT["manifest"]))
    assert inference_view(manifest, "eval") == DOCUMENT["expected"]["inference_view_eval"]
    assert all("expected" not in item for item in inference_view(manifest, "train"))
    with pytest.raises(DefinitionError):
        inference_view(manifest, "holdout")


def test_succession_reports_added_cases_and_changed_splits():
    v1 = validate_manifest(encode(DOCUMENT["manifest"]))
    v2 = validate_manifest(encode(DOCUMENT["v2"]))
    assert check_succession(v1, v2) == DOCUMENT["expected"]["succession"]
    same = validate_manifest(encode(DOCUMENT["v2_same_cases"]))
    assert check_succession(v1, same) == DOCUMENT["expected"]["succession_same_cases"]


@pytest.mark.parametrize(
    "name,mutate",
    [
        ("unknown-root-key", lambda m: m.update(note="x")),
        ("bad-schema-version", lambda m: m.update(schema_version=2)),
        ("dataset-extra-key", lambda m: m["dataset"].update(owner="x")),
        ("case-missing-expected", lambda m: m["dataset"]["cases"][0].pop("expected")),
        ("case-extra-key", lambda m: m["dataset"]["cases"][0].update(weight=1)),
        ("duplicate-case-id", lambda m: m["dataset"]["cases"][1].update(case_id="c1")),
        ("bad-case-id", lambda m: m["dataset"]["cases"][0].update(case_id="c 1")),
        ("non-string-expected", lambda m: m["dataset"]["cases"][0].update(expected=None)),
        ("empty-cases", lambda m: m["dataset"].update(cases=[])),
        ("no-splits", lambda m: m.update(splits={})),
        ("unknown-case-in-split", lambda m: m["splits"]["eval"].append("ghost")),
        ("case-in-two-splits", lambda m: m["splits"]["train"].append("c3")),
        ("case-in-no-split", lambda m: m["splits"]["train"].remove("c5")),
        ("bad-split-name", lambda m: m["splits"].update(**{"eval set": ["c3"]})),
        ("digest-mismatch", lambda m: m["digest"].update(cases_sha256="0" * 64)),
        ("digest-uppercase", lambda m: m["digest"].update(cases_sha256=m["digest"]["cases_sha256"].upper())),
        ("digest-wrong-algorithm", lambda m: m["digest"].update(algorithm="sha1")),
        ("digest-extra-key", lambda m: m["digest"].update(splits_sha256="0" * 64)),
        ("revision-zero", lambda m: m["dataset"].update(revision=0)),
        ("revision-boolean", lambda m: m["dataset"].update(revision=True)),
    ],
)
def test_invalid_manifests_are_refused(name, mutate):
    document = copy.deepcopy(DOCUMENT["manifest"])
    mutate(document)
    with pytest.raises(DefinitionError):
        validate_manifest(encode(document))


def test_version_specific_codes_and_document_refusals():
    document = copy.deepcopy(DOCUMENT["manifest"])
    document["schema_version"] = 3
    with pytest.raises(DefinitionError) as raised:
        validate_manifest(encode(document))
    assert raised.value.code == "UNSUPPORTED_VERSION"
    document = copy.deepcopy(DOCUMENT["manifest"])
    document["digest"]["algorithm"] = "md5"
    with pytest.raises(DefinitionError) as raised:
        validate_manifest(encode(document))
    assert raised.value.code == "UNSUPPORTED_VERSION"
    for raw in (b"", b"[]", b"null", b"\xff", "text"):  # type: ignore[arg-type]
        with pytest.raises(DefinitionError):
            validate_manifest(raw)
    duplicate = encode(DOCUMENT["manifest"]).replace(
        b'"schema_version":1,', b'"schema_version":1,"schema_version":1,'
    )
    with pytest.raises(DefinitionError):
        validate_manifest(duplicate)


def test_reordering_cases_changes_the_digest():
    document = copy.deepcopy(DOCUMENT["manifest"])
    cases = document["dataset"]["cases"]
    cases[0], cases[1] = cases[1], cases[0]
    # Same cases in another order: the recorded digest no longer matches.
    with pytest.raises(DefinitionError):
        validate_manifest(encode(document))
    document["digest"]["cases_sha256"] = canonical_digest(cases)
    assert validate_manifest(encode(document))["splits"] == DOCUMENT["manifest"]["splits"]


def test_succession_refuses_identity_and_revision_violations():
    v1 = validate_manifest(encode(DOCUMENT["manifest"]))
    v2 = validate_manifest(encode(DOCUMENT["v2"]))
    other = copy.deepcopy(v2)
    other["dataset"]["dataset_id"] = "other-001"
    with pytest.raises(DefinitionError):
        check_succession(v1, other)
    for revision in (1, 0, True):
        stale = copy.deepcopy(v2)
        stale["dataset"]["revision"] = revision
        with pytest.raises(DefinitionError):
            check_succession(v1, stale)
    with pytest.raises(DefinitionError):
        check_succession(v2, v1)
