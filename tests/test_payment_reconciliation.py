import json
import subprocess
import sys

from evaluation.evaluate_decisions import PAYMENT, evaluate_claims, independent_command


def test_payment_reconciliation_through_cli(tmp_path):
    cases = json.loads(PAYMENT.read_text(encoding="utf-8"))
    labels = {case["id"]: case for case in cases}
    command = independent_command(tmp_path, cases)
    result = subprocess.run([sys.executable, "-B", "-m", "vericlaim", *command], check=True, capture_output=True)
    claims = json.loads(result.stdout)["claims"]
    assert {claim["claim_id"] for claim in claims} == labels.keys()
    for row in evaluate_claims(claims, labels):
        assert row["outcome"] == row["expected"], row
        assert row["report_checks_passed"] and row["citation_valid"], row
    for claim in claims:
        case = labels[claim["claim_id"]]
        context = claim["analysis"]["decision_context"]
        if "finding" in case:
            assert claim["decision"]["amounts"] is None
            assert context["repair_proofs"] == {}
            finding = next(row for row in context["consistency"]["findings"] if row["code"] == case["finding"])
            sources = {row["evidence_id"]: row for row in claim["analysis"]["validated_evidence_store"]["evidences"]}
            fields = {field for ref in finding["evidence_ids"] for field in sources[ref]["attributes"]}
            assert len(finding["evidence_ids"]) >= 2
            assert fields >= {"repair_item", "repair_total_eur" if case["finding"] == "quote_items_total_mismatch" else "repair_scope"}
        else:
            proof, = context["repair_proofs"].values()
            assert proof["itemized"]
            assert sum(item["amount_cents"] for item in proof["components"] if item["incident_relationship"] == "matched") == case["eligible_cents"]
