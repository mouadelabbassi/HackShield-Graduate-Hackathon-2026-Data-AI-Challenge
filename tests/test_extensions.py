import io
import json
import wave
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from evaluation.evaluate_decisions import independent_command
from evaluation.extension_dashboard import ROOT, load, summary
from vericlaim.advisor import projection, validate_advice
from vericlaim.demo import LocalDemo, local_model_settings
from vericlaim.domain import classify_domain, corroborated_outside
from vericlaim.letters import letter_sections, settlement_pdf
from vericlaim.specialists.audio import pcm_wave, read_audio, whisper_end_ms
from vericlaim.telemetry import safe_trace_metrics
from vericlaim.workflow import process_manifest


def recording():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * 16000)
    return stream.getvalue()


@dataclass
class TestSpeechAdapter:
    __test__ = False
    revision: str = "a" * 64

    def transcribe(self, _):
        return [{"text": "There was no impact.", "language": "en", "start_ms": 0, "end_ms": 900,
                 "model_revision": self.revision, "uncertain": False}]


class EmptySpeechAdapter(TestSpeechAdapter):
    def transcribe(self, _):
        return []


class FailingSpeechAdapter(TestSpeechAdapter):
    def transcribe(self, _):
        raise RuntimeError("runtime failed")


def dossier(tmp, attach_recording):
    manifest, _, registry, _, catalog = independent_command(tmp, [
        {"id": "synthetic-letter", "description": "A truck struck the left front door."}
    ])
    if attach_recording:
        path = Path(manifest)
        rows = json.loads(path.read_text())
        rows[0]["attachments"].append("statement.wav")
        path.write_text(json.dumps(rows), encoding="utf-8")
        (path.parent / "attachments/0/statement.wav").write_bytes(recording())
    return Path(manifest), Path(registry), Path(catalog)


def test_audio_validation_and_safe_states():
    wav = recording()
    assert pcm_wave(wav)[1] == 1000
    assert read_audio(wav, None)["status"] == "unavailable"
    assert read_audio(wav[:-1], None)["status"] == "input_rejected"
    assert read_audio(wav, TestSpeechAdapter())["status"] == "completed"
    assert read_audio(wav, EmptySpeechAdapter())["status"] == "empty"
    assert read_audio(wav, FailingSpeechAdapter())["status"] == "inference_failed"
    assert whisper_end_ms(2, 1990) == 1990
    assert whisper_end_ms(2, 1950) == 2000


def test_audio_can_trigger_review_but_transcript_does_not_reach_arbiter(tmp_path):
    manifest, registry, catalog = dossier(tmp_path, True)
    row, = process_manifest(manifest, policies=registry, contract_catalog=catalog, audio=TestSpeechAdapter())
    assert row["decision"]["outcome"] == "human_review"
    assert row["decision"]["amounts"] is None
    context = row["analysis"]["decision_context"]
    assert "There was no impact." not in json.dumps(context)
    assert "There was no impact." not in json.dumps(projection(context))
    observations = row["analysis"]["validated_evidence_store"]["evidences"]
    audio, = [record for record in observations if record["source_type"] == "audio"]
    found = next(item for item in row["decision"]["unresolved_issues"] if item["code"] == "audio_event_conflict")
    assert audio["evidence_id"] in found["evidence_ids"]
    assert audio["source_ref"].endswith("#ms=0-900")


def test_unprocessed_supplied_audio_abstains_without_discarding_other_evidence(tmp_path):
    manifest, registry, catalog = dossier(tmp_path, True)
    row, = process_manifest(manifest, policies=registry, contract_catalog=catalog)
    decision = row["decision"]
    assert decision["outcome"] == "human_review" and decision["amounts"] is None
    assert decision["citation_validation"] == "valid"
    assert any(item["code"] == "audio_extraction_incomplete" for item in decision["unresolved_issues"])


def test_bilingual_letter_preserves_report_amounts_and_references(tmp_path):
    manifest, registry, catalog = dossier(tmp_path, False)
    row, = process_manifest(manifest, policies=registry, contract_catalog=catalog)
    audit = {"claim_id": row["claim_id"], "automated_decision": row["decision"],
             "validated_evidence_store": row["analysis"]["validated_evidence_store"]}
    for language, expected in (("en", "1050.00 EUR"), ("fr", "1050,00 EUR")):
        sections = letter_sections(audit, language)
        text = str(sections)
        assert expected in text and "D-5" in text
        assert "1200" in text and "150" in text
        if language == "fr":
            assert "Projet à valider" in text
    pytest.importorskip("reportlab")
    doc = settlement_pdf(audit, "fr")
    assert doc == settlement_pdf(audit, "fr")
    assert "1050,00 EUR" in "".join(page.extract_text() for page in PdfReader(io.BytesIO(doc)).pages)


def test_domain_fallback_and_advisor_rejects_invented_citations(tmp_path):
    result = classify_domain("Réparation de la toiture de la maison", tmp_path)
    assert result["baseline"] == "home" and result["status"] == "model_unavailable"
    assert not corroborated_outside(result)
    decision = {"outcome": "human_review", "amounts": None, "reasons": [{"evidence_ids": ["ev-allowed"]}]}
    with pytest.raises(ValueError):
        validate_advice('{"outcome":"covered","evidence_ids":["ev-invented"],"net_cents":500}', decision, {"ev-allowed"})
    assert validate_advice('{"outcome":"covered","evidence_ids":["ev-allowed"],"net_cents":500}',
                           decision, {"ev-allowed"}) == ("disagrees", "covered")


def test_corroborated_outside_domain_skips_specialists_and_arbiter(tmp_path, monkeypatch):
    manifest, registry, catalog = dossier(tmp_path, False)
    monkeypatch.setattr("vericlaim.workflow.classify_domain", lambda *_: {
        "baseline": "home", "predicted": "home", "backend": "nli", "status": "classified",
    })
    row, = process_manifest(manifest, policies=registry, contract_catalog=catalog, domain_model=tmp_path)
    assert row["execution"]["stages"] == ()
    assert row["analysis"]["validated_evidence_store"] is None
    assert row["decision"]["outcome"] == "human_review" and row["decision"]["amounts"] is None


def test_optional_api_reuses_local_backend(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from vericlaim.api import create_app

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.get("/health").json() == {"status": "ready"}
        assert "/claims/{key}/letter/{language}" in client.get("/openapi.json").json()["paths"]
        assert client.get("/claims/official-pack-0/decision").json()["amounts"] is None
        assert client.get("/claims/official-pack-0/evidence").json()["claim_id"] == "CLM-SYN-001"
        assert client.post("/claims", json={}).status_code == 403
        token = client.get("/session").json()["token"]
        assert client.post("/claims", json={}, headers={"Origin": "http://127.0.0.1", "X-VeriClaim-Token": token}).status_code == 400


def test_telemetry_export_uses_only_numeric_allowlisted_fields():
    trace = {"run_id": "a" * 32, "wall_seconds": 3, "intake_seconds": float("nan"),
             "claim_id": "claim-private", "stages": [
                 {"stage": "document", "accepted_evidence": "sensitive text", "errors": ["sensitive error"]},
                 {"stage": "audio", "accepted_evidence": 1, "errors": [], "transcript": "sensitive transcript"},
             ]}
    assert safe_trace_metrics(trace) == {"run_id": "a" * 32, "wall_seconds": 3, "document_error_count": 1,
                                         "audio_evidence_count": 1, "audio_error_count": 0}


def test_published_dashboard_extension_data_matches_benchmarks():
    assert load(ROOT / "vericlaim/web/evaluation.json")["extensions"] == summary()


def test_saved_model_paths_resolve_from_the_local_config(tmp_path):
    path = tmp_path / "models.json"
    assert local_model_settings(path) == {}
    path.write_text(json.dumps({"audio_model": "whisper", "audio_sha256": "a" * 64,
                                "model_manifest": "vision/manifest.json", "model_sha256": "b" * 64}))
    settings = local_model_settings(path)
    assert settings["audio_model"] == tmp_path / "whisper"
    assert settings["model_manifest"] == tmp_path / "vision/manifest.json"
    path.write_text('{"audio_model":"whisper"}')
    with pytest.raises(ValueError):
        local_model_settings(path)


def test_audio_profile_rejects_model_with_unexpected_digest(tmp_path, monkeypatch):
    monkeypatch.setattr("vericlaim.demo.local_whisper", lambda _: SimpleNamespace(revision="b" * 64))
    app = LocalDemo(tmp_path / "state", audio_model=tmp_path / "whisper", audio_sha256="a" * 64)
    try:
        assert app.info()["audio_model"] is None
        assert app.info()["audio_status"] == "verification_failed"
    finally:
        app.close()
