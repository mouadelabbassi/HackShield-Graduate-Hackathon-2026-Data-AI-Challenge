import hashlib
import re
from copy import deepcopy
from datetime import date
from urllib.parse import quote

from .evidence import EvidenceError, encode_evidence_json, validate_specialist_records
from .models import Attachment, Issue
from .specialists import Observation, SpecialistOutput
from .specialists.audio import valid_segment
from .specialists.document import FIELD_NAMES
from .specialists.image import DamageDetection, DamageDetector, valid_detection


DOCUMENT_FIELDS = set(FIELD_NAMES.values())
SVG_FIELDS = {"title": "svg_title", "desc": "svg_description", "text": "svg_caption"}
ATTACHMENT_METHODS = {
    "text/plain": {"txt_field"},
    "application/pdf": {"pdf_text", "pdf_ocr"},
    "image/svg+xml": {"synthetic_svg_metadata"},
    "image/png": {"raster_preprocessing", "vehicle_detector"},
    "image/jpeg": {"raster_preprocessing", "vehicle_detector"},
    "audio/wav": {"whisper_segment"},
}
METHOD_DESCRIPTIONS = {
    "form_field": "Field declared in the claim form.",
    "txt_field": "Labeled field read from the text attachment.",
    "pdf_text": "Labeled field read from the PDF text layer.",
    "pdf_ocr": "Labeled field read by OCR.",
    "synthetic_svg_metadata": "Text read from synthetic SVG metadata.",
    "raster_preprocessing": "Dimensions measured during raster preprocessing.",
    "vehicle_detector": "Region proposed by the configured vehicle-damage detector.",
    "whisper_segment": "Machine-transcribed statement. Its content is unverified.",
}
CONFIDENCE_BASIS = {"pdf_ocr": "minimum_ocr_word_score", "vehicle_detector": "detector_score",
                    "whisper_segment": "transcript_quality_gate"}


def valid_document_field(key: str, value: object) -> bool:
    if key not in DOCUMENT_FIELDS or type(value) is not str or not value.strip() or len(value) > 256:
        return False
    if key == "repair_total_eur":
        return re.fullmatch(r"(?:0|[1-9][0-9]{0,8})\.[0-9]{2}", value) is not None
    if key == "repair_item":
        return re.fullmatch(r"[^|]+ \| (?:0|[1-9][0-9]{0,8})\.[0-9]{2}", value) is not None
    if key == "estimate_date":
        try:
            return date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False
    return True


def valid_attachment_finding(observation: Observation) -> bool:
    locator, method, attributes = observation.locator, observation.method, observation.attributes
    if method == "whisper_segment":
        return valid_segment(locator, attributes) and observation.confidence == (0.0 if attributes["uncertain"] else 1.0)
    if method in {"txt_field", "pdf_text", "pdf_ocr"}:
        if method == "txt_field":
            pattern = r"line=[1-9][0-9]*"
        else:
            line_kind = "ocr_line" if method == "pdf_ocr" else "line"
            pattern = rf"page=[1-9][0-9]*&{line_kind}=[1-9][0-9]*"
        return re.fullmatch(pattern, locator) is not None and len(attributes) == 1 and all(
            valid_document_field(key, value) for key, value in attributes.items()
        )
    if method == "synthetic_svg_metadata":
        match = re.fullmatch(r"/svg/(title|desc|text)\[[1-9][0-9]*\]", locator)
        return match is not None and set(attributes) == {SVG_FIELDS[match[1]]} and all(
            type(value) is str and 0 < len(value) <= 256 for value in attributes.values()
        )
    if method == "raster_preprocessing":
        dimensions = {"source_width", "source_height", "image_width", "image_height"}
        return locator == "image" and set(attributes) == dimensions | {"color_mode"} and (
            attributes["color_mode"] == "RGB"
            and all(type(attributes[key]) is int and attributes[key] > 0 for key in dimensions)
            and attributes["image_width"] <= attributes["source_width"]
            and attributes["image_height"] <= attributes["source_height"]
        )
    if method == "vehicle_detector":
        keys = {"damage_label", "box_xyxy", "model_id", "model_revision", "image_width", "image_height"}
        if re.fullmatch(r"region=[1-9][0-9]*", locator) is None or set(attributes) not in (keys, keys | {"polygon_xy"}):
            return False
        detection = DamageDetection(attributes["damage_label"], observation.confidence, attributes["box_xyxy"],
                                    attributes.get("polygon_xy", ()))
        return valid_detection(detection, attributes["image_width"], attributes["image_height"])
    return False


def specialist_records(
    output: SpecialistOutput, *, claim_id: str, producer: str, form_fields: dict | None = None,
    attachment: Attachment | None = None, allow_svg_metadata: bool = False,
    ocr_enabled: bool = False, detector: DamageDetector | None = None,
    grounded: dict[tuple[str, str], Observation] | None = None,
) -> list[dict]:
    if (
        not isinstance(output, SpecialistOutput) or type(output.observations) is not tuple
        or type(output.issues) is not tuple
        or any(
            not isinstance(issue, Issue)
            or any(type(item) is not str for item in (issue.code, issue.field, issue.message))
            for issue in output.issues
        )
    ):
        raise EvidenceError("invalid_specialist_output", "Specialist did not return a valid output.")
    records = []
    for observation in output.observations:
        if (
            not isinstance(observation, Observation) or type(observation.locator) is not str
            or type(observation.method) is not str or type(observation.attributes) is not dict
            or type(observation.confidence) not in (int, float) or not 0 <= observation.confidence <= 1
        ):
            raise EvidenceError("invalid_specialist_output", "Specialist returned an invalid observation.")
        method = observation.method
        if method not in CONFIDENCE_BASIS and observation.confidence != 1:
            raise EvidenceError("invalid_specialist_output", "Literal observations must use literal confidence.")
        if attachment is None:
            expected = form_fields.get(observation.locator) if form_fields is not None else None
            if producer != "form" or method != "form_field" or expected is None:
                raise EvidenceError("invalid_provenance", "Form observation did not match an authorized field.")
            if encode_evidence_json(expected) != encode_evidence_json(observation.attributes):
                raise EvidenceError("invalid_provenance", "Form observation disagrees with the normalized field.")
            source_ref, source_type = observation.locator, "form"
        else:
            if (
                producer != attachment.role or method not in ATTACHMENT_METHODS.get(attachment.media_type, set())
                or (method == "synthetic_svg_metadata" and not allow_svg_metadata)
                or not valid_attachment_finding(observation)
            ):
                raise EvidenceError("invalid_provenance", "Observation did not match its assigned attachment.")
            if method == "pdf_ocr" and not ocr_enabled:
                raise EvidenceError("invalid_provenance", "No OCR adapter was authorized for this run.")
            if method == "vehicle_detector" and (
                detector is None or observation.attributes["model_id"] != detector.model_id
                or observation.attributes["model_revision"] != detector.revision
            ):
                raise EvidenceError("invalid_provenance", "Observation did not match the configured detector.")
            expected = grounded.get((method, observation.locator)) if grounded is not None else None
            if (
                expected is None or expected.confidence != observation.confidence
                or encode_evidence_json(expected.attributes, sort_keys=True)
                != encode_evidence_json(observation.attributes, sort_keys=True)
            ):
                raise EvidenceError("invalid_provenance", "Observation is unsupported by the verified source.")
            source_ref = quote(attachment.source_ref) + "#" + observation.locator
            source_type = "pdf" if producer == "document" else producer
        identity = encode_evidence_json([
            claim_id, producer, source_ref, method, attachment.sha256 if attachment else None,
            observation.confidence, observation.attributes,
        ], sort_keys=True).encode("utf-8")
        record = {
            "evidence_id": "ev-" + hashlib.sha256(identity).hexdigest(),
            "source_type": source_type,
            "source_ref": source_ref,
            "claim": METHOD_DESCRIPTIONS[method],
            "confidence": observation.confidence,
            "confidence_basis": CONFIDENCE_BASIS.get(method, "literal_observation"),
            "producer": producer,
            "claim_id": claim_id,
            "extraction_method": method,
            "attributes": deepcopy(observation.attributes),
        }
        if attachment is not None:
            record["attachment_sha256"] = attachment.sha256
        records.append(record)
    methods = {record["extraction_method"] for record in records}
    if "vehicle_detector" in methods and "raster_preprocessing" not in methods:
        raise EvidenceError("invalid_provenance", "Detector findings require the verified raster geometry.")
    validate_specialist_records(records)
    return records
