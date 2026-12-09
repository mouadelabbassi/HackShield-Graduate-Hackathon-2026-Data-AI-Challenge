import json
import subprocess
import sys
from pathlib import Path

from vericlaim.pipeline import prepare_claims


PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data"


def test_specialist_plan_is_deterministic_and_scoped_by_role():
    manifest = DATA / "sample-claim" / "claim.json"

    plan, = prepare_claims(manifest, official_fixtures=True)

    assert (plan,) == prepare_claims(manifest, official_fixtures=True)
    assert plan.state == "ready"
    assert [step.specialist for step in plan.steps] == ["form", "document", "image"]
    assert all(step.status == "planned" for step in plan.steps)
    assert plan.steps[0].source_refs == ("claim.json#",)
    assert plan.steps[1].source_refs == ("repair-estimate.txt",)
    assert plan.steps[2].source_refs == (
        "damage-left-side.svg", "damage-front-bumper.svg", "damage-rear-view.svg"
    )


def test_unavailable_role_does_not_create_an_intake_error():
    manifest = DATA / "synthetic-dataset" / "claims.json"
    policies = DATA / "synthetic-dataset" / "policies.json"

    _, second, _, fourth = prepare_claims(
        manifest, dossier_root=DATA, policy_registry=policies, official_fixtures=True
    )

    assert second.state == fourth.state == "ready"
    assert second.steps[1].specialist == "document"
    assert second.steps[1].status == "unavailable"
    assert second.steps[1].source_refs == ()
    assert fourth.steps[2].specialist == "image"
    assert fourth.steps[2].status == "unavailable"


def test_missing_attachment_degrades_otherwise_valid_case(tmp_path):
    data = json.loads((DATA / "sample-claim" / "claim.json").read_text(encoding="utf-8"))
    data["attachments"] = ["missing.pdf"]
    manifest = tmp_path / "claim.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    plan, = prepare_claims(manifest)

    assert plan.state == "degraded"
    assert plan.issues[0].code == "missing_file"
    assert [step.status for step in plan.steps] == ["planned", "unavailable", "unavailable"]


def test_invalid_claim_schedules_no_specialists(tmp_path):
    plan, = prepare_claims(tmp_path / "missing.json")

    assert plan.state == "invalid_input"
    assert plan.claim is None
    assert plan.steps == ()


def test_path_escape_blocks_all_specialist_steps_for_claim(tmp_path):
    data = json.loads((DATA / "sample-claim" / "claim.json").read_text(encoding="utf-8"))
    (tmp_path / "ok.txt").write_text("A valid local estimate.", encoding="utf-8")
    data["attachments"] = ["ok.txt", "../outside.txt"]
    manifest = tmp_path / "claim.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    plan, = prepare_claims(manifest)

    assert plan.state == "invalid_input"
    assert plan.issues[0].code == "unsafe_attachment_path"
    assert plan.steps == ()
    assert plan.claim_id == "CLM-DEMO-001"
    assert plan.form_ref == "claim.json#"


def test_cli_outputs_json_for_success_and_failure(tmp_path):
    valid = subprocess.run(
        [sys.executable, "-B", "-m", "vericlaim", "data/sample-claim/claim.json", "--official-fixtures"],
        cwd=PROJECT, capture_output=True, text=True, check=False,
    )
    invalid = subprocess.run(
        [sys.executable, "-B", "-m", "vericlaim", str(tmp_path / "missing.json")],
        cwd=PROJECT, capture_output=True, text=True, check=False,
    )

    assert valid.returncode == 0
    valid_claim = json.loads(valid.stdout)["claims"][0]
    assert valid_claim["claim"]["incident"]["estimated_amount_eur"] == "1850.00"
    assert valid_claim["state"] == "ready"
    assert invalid.returncode == 1
    assert json.loads(invalid.stdout)["claims"][0]["issues"][0]["code"] == "missing_file"
