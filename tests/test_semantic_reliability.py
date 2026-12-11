import json
from pathlib import Path

import pytest
from PIL import Image

from evaluation.damage_type_benchmark import CASES, evaluate_case
from evaluation.evaluate_decisions import RELEASE_AUDIT, ROOT, SEMANTIC_CONTROLS, SEMANTIC_STRESS, evaluate, independent_command
from vericlaim.claim_semantics import DAMAGE_TYPE_PHRASES, interpret_narrative
from vericlaim.demo import WEB, read_evaluation
from vericlaim.model_bundle import VEHIDE_CLASSES
from vericlaim.specialists.image import DamageDetection
from vericlaim.workflow import process_manifest


@pytest.mark.parametrize("fixture", [SEMANTIC_STRESS, SEMANTIC_CONTROLS, RELEASE_AUDIT],
                         ids=["stress", "controls", "release-audit"])
def test_assertion_cases_require_supported_automatic_outcomes(tmp_path, fixture):
    cases = json.loads(fixture.read_text(encoding="utf-8"))
    labels = {case["id"]: case for case in cases}
    result = evaluate(independent_command(tmp_path, cases), set(labels), labels, 1)
    assert result["status"] == "evaluated", result
    mismatches = []
    for row in result["repeats"][0]["claims"]:
        assert row["citation_valid"], row
        if row["outcome"] != "covered":
            assert row["amounts"] is None, row
        if row["outcome"] != row["expected"]:
            mismatches.append(row)
    if fixture == SEMANTIC_CONTROLS:
        legacy, = mismatches
        assert legacy["outcome"] == "human_review" and legacy["expected"] == "covered"
        assert not interpret_narrative(labels[legacy["claim_id"]]["description"]).damage
    else:
        assert not mismatches


def test_appearance_vocabulary_covers_only_the_vehide_taxonomy():
    assert set(DAMAGE_TYPE_PHRASES) == {canonical for _, canonical in VEHIDE_CLASSES}


@pytest.mark.parametrize("key,text,damage_type,score,expected", CASES, ids=[case[0] for case in CASES])
def test_canonical_type_comparison_stays_advisory(key, text, damage_type, score, expected):
    result = evaluate_case(text, damage_type, score)
    assert result["agreement"] is expected, (key, result)
    assert result["evidence_ids"] == (["ev-3", "ev-5"] if expected else [])
    assert result["fraud_unchanged"] and not result["zone_assessed"] and not result["material"]
    assert result["repair_proof_count"] == 0


def test_separate_contact_assertions_do_not_share_one_incident_identity():
    interpretation = interpret_narrative("A van struck the left door. A cart hit the right fender.")
    assert interpretation.unresolved_clauses and interpretation.damage_relation == "unresolved"


def test_bare_lateral_label_does_not_establish_a_claimed_contact():
    interpretation = interpret_narrative("Lateral impact.")
    assert interpretation.assertion == "unverified" and interpretation.damage_relation == "unresolved"


def test_default_dashboard_uses_the_verified_release_summary():
    full = read_evaluation(ROOT / "results/evaluation.json")
    default = read_evaluation(WEB / "evaluation.json")
    assert full is not None and default is not None
    assert {"semantic_stress", "semantic_controls", "final_holdout"} <= full["suites"].keys()
    assert default == {**full, "suites": {name: {key: value for key, value in suite.items() if key != "repeats"}
                                         for name, suite in full["suites"].items()}}


class TestAppearanceDetector:
    __test__ = False
    model_id = "appearance-fixture"
    revision = "test-v1"

    def predict(self, _image):
        return [DamageDetection("dent", 0.91, (2.0, 3.0, 16.0, 12.0))]


def test_worker_detector_type_agreement_preserves_decision_and_fraud(tmp_path):
    cases = [
        {"id": "appearance-supported", "description": "An impact dented the left front door.",
         "scope": "left front door dent"},
        {"id": "appearance-near-miss", "description": "A collision on the left front door was avoided."},
    ]
    manifest_name, _, policies, _, catalog = independent_command(tmp_path, cases)
    manifest = Path(manifest_name)
    packet = json.loads(manifest.read_text(encoding="utf-8"))
    for i, row in enumerate(packet):
        with Image.new("RGB", (24, 16), "white") as image:
            image.save(tmp_path / "uploads" / "attachments" / str(i) / "raster.png")
        row["attachments"].append("raster.png")
    manifest.write_text(json.dumps(packet), encoding="utf-8")
    options = {"policies": Path(policies), "contract_catalog": Path(catalog)}
    without = process_manifest(manifest, **options)
    with_model = process_manifest(manifest, **options, detector=TestAppearanceDetector())
    for i, (baseline, observed) in enumerate(zip(without, with_model)):
        decision = observed["decision"]
        assert decision["outcome"] == baseline["decision"]["outcome"] == ("covered" if i == 0 else "human_review")
        assert decision["amounts"] == baseline["decision"]["amounts"]
        assert decision["fraud"] == baseline["decision"]["fraud"]
        assert decision["citation_validation"] == "valid"
        store = observed["analysis"]["validated_evidence_store"]
        finding = next((row for row in store["consistency"]["findings"] if row["code"] == "damage_type_agreement"), None)
        assert (finding is not None) == (i == 0)
        if finding:
            refs = set(finding["evidence_ids"])
            sources = {row["extraction_method"] for row in store["evidences"] if row["evidence_id"] in refs}
            assert sources == {"form_field", "vehicle_detector"} and finding["material"] is False
