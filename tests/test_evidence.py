import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from vericlaim.evidence import (
    ApprovedFacts,
    EvidenceError,
    EvidenceSource,
    merge_evidence,
    serialize_decision_store,
    validate_evidence_store,
)


@pytest.fixture
def store():
    return {
        "claim_id": "example-1",
        "domain": "auto",
        "evidences": [],
        "fraud": {"score": 0.0, "signals": []},
        "consistency": {"status": "ambiguous", "issues": []},
    }


def record(evidence_id):
    return {
        "evidence_id": evidence_id,
        "source_type": "form",
        "source_ref": "claim.json#/incident/date",
        "claim": "The declared incident date is 2026-11-17.",
        "confidence": 1.0,
        "attributes": {"incident_date": "2026-11-17"},
    }


def test_validates_unmodified_official_example():
    project = Path(__file__).resolve().parents[1]
    example = project / "data" / "sample-claim" / "expected-evidence-store.json"
    store = json.loads(example.read_text(encoding="utf-8"))

    validate_evidence_store(store)


@pytest.mark.parametrize(("field", "value"), [
    ("evidence_id", "invalid"),
    ("evidence_id", "ev-valid-prefix\n"),
    ("source_type", "script"),
    ("confidence", -0.01),
    ("confidence", 1.01),
    ("confidence", True),
    ("confidence", float("nan")),
    ("attributes", {"value": float("inf")}),
])
def test_rejects_invalid_evidence_records(store, field, value):
    evidence = record("ev-form-date")
    evidence[field] = value
    store["evidences"] = [evidence]

    with pytest.raises(EvidenceError) as failure:
        validate_evidence_store(store)

    assert failure.value.code == "invalid_evidence_store"


@pytest.mark.parametrize("field", ["claim_id", "fraud", "consistency"])
def test_requires_store_fields(store, field):
    del store[field]

    with pytest.raises(EvidenceError) as failure:
        validate_evidence_store(store)

    assert failure.value.code == "invalid_evidence_store"


def test_rejects_duplicate_ids_in_existing_store(store):
    store["evidences"] = [record("ev-form-date"), record("ev-form-date")]

    with pytest.raises(EvidenceError) as failure:
        validate_evidence_store(store)

    assert failure.value.code == "duplicate_evidence_id"


def test_merge_keeps_order_and_leaves_inputs_independent(store):
    store["evidences"] = [record("ev-form-date")]
    new_records = [record("ev-form-amount"), record("ev-form-policy")]

    merged = merge_evidence(store, new_records)

    assert [item["evidence_id"] for item in merged["evidences"]] == [
        "ev-form-date", "ev-form-amount", "ev-form-policy"
    ]
    merged["evidences"][0]["attributes"]["incident_date"] = "changed"
    merged["evidences"][1]["attributes"]["incident_date"] = "changed"
    assert store["evidences"][0]["attributes"]["incident_date"] == "2026-11-17"
    assert new_records[0]["attributes"]["incident_date"] == "2026-11-17"


@pytest.mark.parametrize(("new_ids", "error_code"), [
    (["ev-form-date"], "duplicate_evidence_id"),
    (["ev-new", "ev-new"], "duplicate_evidence_id"),
    (["ev-new", "bad-id"], "invalid_evidence_store"),
])
def test_failed_merge_is_atomic(store, new_ids, error_code):
    store["evidences"] = [record("ev-form-date")]
    before = deepcopy(store)

    with pytest.raises(EvidenceError) as failure:
        merge_evidence(store, [record(item) for item in new_ids])

    assert failure.value.code == error_code
    assert store == before


@pytest.mark.parametrize("attributes", [
    {"nested": {1: "numeric key", "1": "string key"}},
    {"tuple": ("would become a list",)},
])
def test_rejects_evidence_that_cannot_round_trip_losslessly(store, attributes):
    evidence = record("ev-form-date")
    evidence["attributes"] = attributes
    store["evidences"] = [evidence]

    with pytest.raises(EvidenceError, match="valid JSON values"):
        validate_evidence_store(store)


@pytest.fixture
def decision_inputs(store):
    evidence = record("ev-form-date")
    store["evidences"] = [evidence]
    locator = evidence["source_ref"]
    source = EvidenceSource(store["claim_id"], "form", "form")
    facts = ApprovedFacts(store["claim_id"], locator, "form", {"incident_date": "2026-11-17"})
    return store, locator, source, facts


def test_decision_snapshot_keeps_only_independently_approved_facts(decision_inputs):
    store, locator, source, facts = decision_inputs
    store["evidences"][0]["claim"] = "Raw source text"
    store["evidences"][0]["attributes"]["raw_text"] = "Raw source text"
    store["evidences"][0]["producer"] = "untrusted producer declaration"
    store["raw_document"] = "Raw source text"
    store["fraud"]["signals"] = ["Raw source text"]
    store["consistency"]["issues"] = ["Raw source text"]

    payload = serialize_decision_store(
        store, claim_id=store["claim_id"], sources={locator: source},
        approved_facts={"ev-form-date": facts},
    )
    store["evidences"][0]["attributes"]["incident_date"] = "changed"
    snapshot = json.loads(payload)

    assert b"Raw source text" not in payload
    assert b"untrusted producer declaration" not in payload
    assert snapshot["evidences"][0]["attributes"] == {"incident_date": "2026-11-17"}
    assert snapshot["evidences"][0]["source_ref"] == locator
    validate_evidence_store(snapshot)


@pytest.mark.parametrize("problem", [
    "missing_locator", "unknown_locator", "other_claim", "wrong_source_type",
    "wrong_producer", "facts_from_another_claim", "facts_from_another_locator", "changed_fact",
])
def test_decision_snapshot_requires_claim_bound_provenance(decision_inputs, problem):
    store, locator, source, facts = decision_inputs
    evidence = store["evidences"][0]
    if problem == "missing_locator":
        del evidence["source_ref"]
    elif problem == "unknown_locator":
        evidence["source_ref"] = "claim.json#/invented"
    elif problem == "other_claim":
        source = replace(source, claim_id="another-claim")
    elif problem == "wrong_source_type":
        source = replace(source, source_type="image")
    elif problem == "wrong_producer":
        evidence["producer"] = "form"
        facts = replace(facts, producer="document")
    elif problem == "facts_from_another_claim":
        facts = replace(facts, claim_id="another-claim")
    elif problem == "facts_from_another_locator":
        facts = replace(facts, source_ref="claim.json#/incident/description")
    elif problem == "changed_fact":
        evidence["attributes"]["incident_date"] = "2026-11-18"

    validate_evidence_store(store)
    with pytest.raises(EvidenceError) as failure:
        serialize_decision_store(
            store, claim_id=store["claim_id"], sources={locator: source},
            approved_facts={"ev-form-date": facts},
        )
    assert failure.value.code == "invalid_provenance"


def test_decision_snapshot_preserves_svg_metadata_and_literal_confidence_semantics(store):
    evidence = record("ev-svg-metadata")
    locator = "damage.svg#/svg/title[1]"
    digest = "f" * 64
    claim_id = store["claim_id"]
    evidence.update({
        "source_ref": locator, "source_type": "image", "claim_id": claim_id,
        "producer": "image", "extraction_method": "synthetic_svg_metadata",
        "confidence_basis": "literal_observation", "attachment_sha256": digest,
        "attributes": {"svg_title": "Synthetic illustration"},
    })
    store["evidences"] = [evidence]
    source = EvidenceSource(claim_id, "image", "image", "synthetic_svg_metadata", "literal_observation", digest)
    facts = ApprovedFacts(claim_id, locator, "image", evidence["attributes"])
    approvals = {"ev-svg-metadata": facts}

    payload = serialize_decision_store(store, claim_id=claim_id, sources={locator: source}, approved_facts=approvals)
    projected, = json.loads(payload)["evidences"]

    for field in ("producer", "extraction_method", "confidence_basis", "attachment_sha256", "confidence"):
        assert projected[field] == evidence[field]
    with pytest.raises(EvidenceError, match="metadata"):
        serialize_decision_store(
            store, claim_id=claim_id, sources={locator: EvidenceSource(claim_id, "image", "image")},
            approved_facts=approvals,
        )
    evidence["producer"] = "document"
    with pytest.raises(EvidenceError, match="producer"):
        serialize_decision_store(store, claim_id=claim_id, sources={locator: source}, approved_facts=approvals)
