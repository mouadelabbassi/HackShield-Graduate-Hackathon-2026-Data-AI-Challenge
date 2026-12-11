import hashlib
import json
import re
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from .arbiter import METHODS as SPECIALIST_CONFIDENCE


SCHEMA_PATH = Path(__file__).resolve().parent.parent / "contracts" / "evidence-store.schema.json"


class EvidenceError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class EvidenceSource:
    claim_id: str
    source_type: str
    producer: str
    extraction_method: str | None = None
    confidence_basis: str | None = None
    attachment_sha256: str | None = None


@dataclass(frozen=True)
class ApprovedFacts:
    claim_id: str
    source_ref: str
    producer: str
    attributes: dict[str, object]


@lru_cache(maxsize=1)
def evidence_validator() -> Draft202012Validator:
    with SCHEMA_PATH.open(encoding="utf-8") as file:
        schema = json.load(file)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def check_json_types(value: object) -> None:
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError("JSON keys must be strings.")
            key.encode("utf-8")
            check_json_types(item)
    elif type(value) is list:
        for item in value:
            check_json_types(item)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) not in (type(None), bool, int, float):
        raise TypeError("Expected a JSON-native value.")


def encode_evidence_json(value: object, *, sort_keys: bool = False) -> str:
    try:
        check_json_types(value)
        return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=sort_keys)
    except (TypeError, ValueError, RecursionError) as error:
        raise EvidenceError("invalid_evidence_store", "EvidenceStore must contain valid JSON values.") from error


def validate_evidence_store(store: object) -> None:
    if not isinstance(store, dict):
        raise EvidenceError("invalid_evidence_store", "Expected an EvidenceStore object.")
    encode_evidence_json(store)
    try:
        evidence_validator().validate(store)
    except ValidationError as error:
        location = error.json_path
        message = f"{location} failed EvidenceStore {error.validator} validation."
        raise EvidenceError("invalid_evidence_store", message) from error

    if not store["claim_id"].strip():
        raise EvidenceError("invalid_evidence_store", "Claim ID cannot be blank.")
    check_evidence_ids(store["evidences"])


def check_evidence_ids(records: list[dict]) -> None:
    seen = set()
    for index, evidence in enumerate(records):
        evidence_id = evidence["evidence_id"]
        if re.fullmatch(r"ev-[a-z0-9-]+", evidence_id) is None:
            raise EvidenceError("invalid_evidence_store", f"Evidence ID at index {index} is invalid.")
        if evidence_id in seen:
            raise EvidenceError("duplicate_evidence_id", f"Evidence ID at index {index} is duplicated.")
        seen.add(evidence_id)


def validate_specialist_records(records: object) -> None:
    encode_evidence_json(records)
    validator = evidence_validator()
    record_schema = validator.schema["properties"]["evidences"]
    try:
        validator.evolve(schema=record_schema).validate(records)
    except ValidationError as error:
        raise EvidenceError(
            "invalid_evidence_store", f"{error.json_path} failed evidence {error.validator} validation."
        ) from error
    check_evidence_ids(records)


def merge_evidence(store: dict, new_records: list[dict]) -> dict:
    validate_evidence_store(store)
    if not isinstance(new_records, list):
        raise EvidenceError("invalid_evidence_store", "New evidence records must be an array.")
    candidate = {**store, "evidences": [*store["evidences"], *new_records]}
    validate_evidence_store(candidate)
    return deepcopy(candidate)


def is_fact_scalar(value: object) -> bool:
    return value is None or type(value) in (bool, int, float) or (type(value) is str and len(value) <= 256)


def project_attributes(approved: dict, reported: dict) -> dict:
    if not approved:
        raise EvidenceError("invalid_provenance", "Each decision record needs approved structured facts.")
    for name, value in approved.items():
        valid_value = is_fact_scalar(value)
        if isinstance(value, list):
            valid_value = len(value) <= 16 and all(is_fact_scalar(item) for item in value)
        if type(name) is not str or re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) is None or not valid_value:
            raise EvidenceError("invalid_provenance", "Approved facts must use named, bounded JSON values.")
        if name not in reported or encode_evidence_json(value) != encode_evidence_json(reported[name]):
            raise EvidenceError("invalid_provenance", "Approved facts differ from the evidence record.")
    return approved


def serialize_decision_store(
    store: dict, *, claim_id: str, sources: dict[str, EvidenceSource],
    approved_facts: dict[str, ApprovedFacts], config=None, trusted_reuse=None, trusted_contract=None,
    trusted_document_failures=None, trusted_audio_failures=None,
) -> bytes:
    """Use source permissions and facts supplied by the coordinator, outside the specialist payload."""
    validate_evidence_store(store)
    if store["claim_id"] != claim_id or not store["evidences"]:
        raise EvidenceError("invalid_provenance", "Expected evidence for the active claim.")
    phase3 = "contract" in store or "assessment_status" in store["fraud"]
    if phase3:
        from .analysis import decision_sections, safe_decision_attributes, validate_analysis_store
        if trusted_contract is None:
            raise EvidenceError("invalid_provenance", "Analysis handoff requires the coordinator's trusted contract.")
        comparison = validate_analysis_store(store, config=config, trusted_reuse=trusted_reuse,
                                             trusted_contract=trusted_contract,
                                             trusted_document_failures=trusted_document_failures,
                                             trusted_audio_failures=trusted_audio_failures)
        sections = decision_sections(store, comparison)
        opaque_claim_id = "claim:" + hashlib.sha256(claim_id.encode("utf-8")).hexdigest()
        if {row["evidence_id"] for row in store["evidences"]} != approved_facts.keys():
            raise EvidenceError("invalid_provenance", "Analysis handoff omitted or inserted evidence.")
    records = []
    for record in store["evidences"]:
        source_ref = record.get("source_ref")
        source = None
        if source_ref and source_ref.strip():
            source = sources.get(record["evidence_id"]) if phase3 else None
            source = source or sources.get(source_ref)
        facts = approved_facts.get(record["evidence_id"])
        if (
            source is None or source.claim_id != claim_id or source.source_type != record["source_type"]
            or facts is None or facts.claim_id != claim_id or facts.source_ref != source_ref
            or facts.producer != source.producer
        ):
            raise EvidenceError("invalid_provenance", "Evidence locator, claim, or producer is unauthorized.")
        attributes = facts.attributes
        if phase3:
            if encode_evidence_json(attributes, sort_keys=True) != encode_evidence_json(record.get("attributes"), sort_keys=True):
                raise EvidenceError("invalid_provenance", "Approved facts differ from the evidence record.")
            attributes = safe_decision_attributes(record, attributes)
            if source.producer == "policy_registry":
                field = attributes["policy_field"]
                attributes["policy_value"] = sections["contract"]["policy"][field]
        else:
            attributes = project_attributes(attributes, record.get("attributes", {}))
        tags = {
            "extraction_method": source.extraction_method,
            "confidence_basis": source.confidence_basis,
            "attachment_sha256": source.attachment_sha256,
        }
        if any(record.get(key) != value for key, value in tags.items()):
            raise EvidenceError("invalid_provenance", "Evidence metadata does not match its approved source.")
        if source.extraction_method is not None or source.confidence_basis is not None:
            if (
                SPECIALIST_CONFIDENCE.get(source.extraction_method)
                != (source.source_type, source.producer, source.confidence_basis)
                or record.get("producer") != source.producer
                or record.get("claim_id") != claim_id
            ):
                raise EvidenceError("invalid_provenance", "Evidence method or producer is unauthorized.")
        if source.attachment_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", source.attachment_sha256):
            raise EvidenceError("invalid_provenance", "Evidence attachment digest is invalid.")
        description = source.extraction_method or source.source_type
        projected = {
            "evidence_id": record["evidence_id"],
            "source_type": source.source_type,
            "source_ref": ("source:" + hashlib.sha256(source_ref.encode("utf-8")).hexdigest()) if phase3 else source_ref,
            "claim": f"Validated {description.replace('_', ' ')} observation.",
            "confidence": record["confidence"],
            "attributes": attributes,
            "producer": source.producer,
            **{key: value for key, value in tags.items() if value is not None},
        }
        if phase3:
            projected["claim_id"] = opaque_claim_id
            if source.source_type == "contract":
                projected["policy_edition_id"] = sections["contract"]["policy"]["edition_id"]
        records.append(projected)
    projection = {
        "claim_id": opaque_claim_id if phase3 else claim_id,
        "domain": store["domain"],
        "evidences": records,
        "fraud": {"score": store["fraud"]["score"], "signals": []},
        "consistency": {"status": store["consistency"]["status"], "issues": []},
    }
    if phase3:
        projection.update(sections)
    return encode_evidence_json(projection).encode("utf-8")
