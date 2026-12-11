import base64
import json
import threading
import time
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from vericlaim.demo import DemoHttpServer, LocalDemo
from vericlaim.yolo import configure_detector


def test_demo_preserves_legacy_policy_and_pins_fresh_eur_policy(tmp_path):
    app = LocalDemo(tmp_path)
    try:
        assert app.info()["demo_policy"]["currency"] == "EUR"
        assert app.local_policy["deductible_eur"] == 150
    finally:
        app.close()
    legacy = dict(app.local_policy, policy_version="local-demo-v1", deductible_eur=300)
    app.registry.write_text(json.dumps([legacy]), encoding="utf-8")
    catalog = json.loads(app.catalog.read_text(encoding="utf-8"))
    catalog["policies"][0]["policy_version"] = "local-demo-v1"
    app.catalog.write_text(json.dumps(catalog), encoding="utf-8")
    reopened = LocalDemo(tmp_path)
    try:
        assert reopened.local_policy == legacy
    finally:
        reopened.close()


def test_model_configuration_distinguishes_off_and_failed(tmp_path):
    assert configure_detector(None, None)[1]["configuration"] == "not_configured"
    detector, status = configure_detector(tmp_path / "missing.json", "0" * 64)
    assert detector is None and status["configuration"] == "verification_failed"


@pytest.fixture(scope="module")
def local_demo(tmp_path_factory):
    app = LocalDemo(tmp_path_factory.mktemp("vericlaim-demo"))
    app.seed_official()
    with DemoHttpServer(0, app) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield app, server
        finally:
            server.shutdown()
            thread.join(timeout=5)
            app.close()


def call(local_demo, path, payload=None, *, headers=None):
    app, server = local_demo
    data = json.dumps(payload).encode() if payload is not None else None
    common = {"Content-Type": "application/json", "Origin": server.origin, "X-VeriClaim-Token": app.token} if data else {}
    request = Request(server.origin + path, data=data, headers={**common, **(headers or {})})
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        body = response.read()
        return response.status, (json.loads(body) if response.headers.get_content_type() == "application/json" else body), response.headers


def attachment(filename, content):
    return {"name": filename, "data": base64.b64encode(content).decode("ascii")}


def submit(local_demo, *files):
    payload = {"authorized_test_data": True, "claim": {
        "incident": {"type": "collision", "date": "2026-11-17", "description": "Collision at the front left door."},
        "estimated_amount_eur": 1850,
    }, "files": list(files)}
    status, response, _ = call(local_demo, "/api/claims", payload)
    assert status == 202, response
    key = response["id"]
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        _, detail, _ = call(local_demo, f"/api/claims/{key}")
        if detail["phase"] in {"complete", "failed"}:
            assert detail["phase"] == "complete", detail
            return key, detail
        time.sleep(0.1)
    pytest.fail("Claim never left the local processing queue.")


def test_mad_quote_cannot_authorize_payment_under_eur_policy(local_demo):
    _, detail = submit(local_demo, attachment("repair-estimate.txt",
        b"Repair area: left front door\nTotal: 1850 MAD\nEstimate date: 2026-11-18\n"))
    decision = detail["data"]["decision"]
    assert decision["outcome"] == "human_review"
    assert decision["amounts"] is None


def test_interface_reports_all_official_cases_from_live_pipeline(local_demo):
    status, html, headers = call(local_demo, "/")
    assert status == 200 and b"VeriClaim" in html and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    status, dashboard, _ = call(local_demo, "/api/dashboard")
    assert status == 200 and dashboard["model"]["status"] == "unavailable"
    expected = {"CLM-DEMO-001": "human_review", "CLM-SYN-001": "human_review", "CLM-SYN-002": "human_review",
                "CLM-SYN-003": "human_review", "CLM-SYN-004": "not_covered"}
    records = [row for row in dashboard["claims"] if row["fixture"]]
    assert {row["claim_id"]: row["outcome"] for row in records} == expected
    assert all(row["citation"] == "valid" for row in records)
    for member in records:
        status, detail, _ = call(local_demo, f"/api/claims/{member['id']}")
        analysis = detail["data"]["analysis"]["validated_evidence_store"]
        decision = detail["data"]["decision"]
        by_id = {row["evidence_id"]: row for row in analysis["evidences"]}
        assert status == 200 and detail["form"]["claim_id"] == member["claim_id"]
        assert decision["decision_confidence"]["level"] == member["confidence"]
        assert all(row["source_ref"] == by_id[row["evidence_id"]]["source_ref"] for row in decision["supporting_evidence"])
    assert dashboard["evaluation"]["suites"]["audit_regression"]["metrics"]["accuracy"] == 1.0


def test_reviewer_can_inspect_source_and_append_outcomes_without_overwriting_proposal(local_demo):
    app, _ = local_demo
    key = next(row["id"] for row in app.store.list_claims() if row["claim_id"] == "CLM-SYN-003")
    status, before, _ = call(local_demo, f"/api/claims/{key}")
    assert status == 200 and before["data"]["decision"]["outcome"] == "human_review"
    assert "contradictory_evidence" in before["data"]["decision"]["review_reasons"]
    source = next(item for item in before["sources"] if item["media_type"] == "text/plain")
    status, original, headers = call(local_demo, source["url"] + "?download=1")
    assert status == 200 and b"1850 EUR" in original and headers["Content-Disposition"].startswith("attachment")
    assert headers["Content-Security-Policy"] == "default-src 'none'; sandbox"
    for action in ("request_information", "not_covered"):
        code, after, _ = call(local_demo, f"/api/claims/{key}/reviews", {
            "outcome": action, "justification": f"Synthetic review recorded as {action} after reading the estimate."})
        assert code == 201 and after["data"] == before["data"]
    assert [event["outcome"] for event in after["reviews"]] == ["request_information", "not_covered"]
    assert after["reviews"][0]["id"] < after["reviews"][1]["id"]
    status, report, headers = call(local_demo, f"/api/claims/{key}/report")
    assert status == 200 and headers["Content-Disposition"] == 'attachment; filename="vericlaim-decision.json"'
    assert report["automated_decision"] == before["data"]["decision"]
    assert report["review_history"] == after["reviews"]
    assert report["validated_evidence_store"] == before["data"]["analysis"]["validated_evidence_store"]
    assert report["original_source_references"]["attachments"] == before["sources"]
    assert report["automated_decision"]["fraud"]["signal_details"]
    _, dashboard, _ = call(local_demo, "/api/dashboard")
    assert not next(claim for claim in dashboard["claims"] if claim["id"] == key)["review_pending"]


def test_upload_validation_and_mutation_require_local_same_origin_session(local_demo):
    app, server = local_demo
    payload = {"authorized_test_data": True, "claim": {"incident": {"type": "collision", "date": "2026-05-10",
                "description": "Impact to the left door."}, "estimated_amount_eur": 1000},
               "files": [attachment("../outside.txt", b"Estimate") ]}
    assert call(local_demo, "/api/claims", payload, headers={"Origin": "http://127.0.0.1:1"})[0] == 403
    assert call(local_demo, "/api/claims", payload, headers={"X-VeriClaim-Token": "wrong"})[0] == 403
    assert call(local_demo, "/api/dashboard", headers={"Host": f"localhost:{server.server_port}"})[0] == 403
    assert call(local_demo, "/api/claims", payload)[0] == 400
    payload["files"] = [{"name": "estimate.txt", "data": "not base64"}]
    assert call(local_demo, "/api/claims", payload)[0] == 400
    payload["files"] = []
    payload["authorized_test_data"] = False
    assert call(local_demo, "/api/claims", payload)[0] == 400
    assert not (app.state / "outside.txt").exists()


def test_incomplete_dossier_and_unavailable_model_preserve_evidence_and_review(local_demo):
    key, claim = submit(local_demo)
    assert claim["data"]["decision"]["outcome"] == "human_review"
    assert any(issue["code"] == "missing_relevant_estimate" for issue in claim["data"]["decision"]["unresolved_issues"])
    assert call(local_demo, f"/api/claims/{key}/sources/99")[0] == 404

    image = BytesIO()
    with Image.new("RGB", (64, 36), (20, 40, 70)) as raster:
        raster.save(image, format="PNG")
    quote = b"Repair area: left front door\nEstimate date: 2026-11-18\nTotal: 1850 EUR\n"
    key, claim = submit(local_demo, attachment("estimate.txt", quote), attachment("photo.png", image.getvalue()))
    assert claim["data"]["decision"]["outcome"] == "covered"
    assert claim["data"]["decision"]["amounts"]["estimated_net_after_deductible_cents"] == 170000
    stages = {row["specialist"]: row for row in claim["data"]["execution"]["stages"]}
    assert stages["image"]["inferences"][0]["outcome"]["status"] == "unavailable"
    store = claim["data"]["analysis"]["validated_evidence_store"]
    assert not any(row["extraction_method"] == "vehicle_detector" for row in store["evidences"])
    app, _ = local_demo
    (app.uploads / key / "estimate.txt").write_text("tampered", encoding="utf-8")
    source = next(row for row in claim["sources"] if row["media_type"] == "text/plain")
    assert call(local_demo, source["url"])[0] == 409


def test_conflicting_document_and_failed_image_stage_are_visible(local_demo):
    first = b"Repair area: left front door\nEstimate date: 2026-11-18\nTotal: 1850 EUR\n"
    second = b"Repair area: left front door\nEstimate date: 2026-11-18\nTotal: 2300 EUR\n"
    _, record = submit(local_demo, attachment("estimate.txt", first), attachment("estimate-2.txt", second),
                       attachment("photo.png", b"\x89PNG\r\n\x1a\ninvalid container"))
    assert record["data"]["decision"]["outcome"] == "human_review"
    reasons = record["data"]["decision"]["unresolved_issues"]
    assert any(row["code"] == "competing_estimates" for row in reasons)
    stage = next(row for row in record["data"]["execution"]["stages"] if row["specialist"] == "image")
    assert stage["status"] == "failed" and stage["inferences"][0]["outcome"]["status"] == "input_rejected"


def test_malformed_manifest_still_produces_a_safe_review_report(local_demo):
    key, record = submit(local_demo, attachment("estimate.txt", b"Repair area: front door"))
    assert record["data"]["decision"]["outcome"] == "human_review"
    assert record["data"]["decision"]["amounts"] is None
    assert call(local_demo, f"/api/claims/{key}/reviews", {"outcome": "made_up", "justification": "Invalid label must fail."})[0] == 400
