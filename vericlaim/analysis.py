import hashlib
import json
import re
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

from .claim_semantics import interpret_narrative, scope_observations
from .consistency import (
    audit_consistency, compare_observations, contract_topics, normalize_incident_type,
)
from .contracts import (
    COVERAGE_CODES, DECISION_RULES, TOPIC_QUERIES, ContractOptions, clause_evidence_id, contract_records,
    decision_policy_edition_id, fixture_corpus, policy_evidence, unresolved_policy_conditions,
)
from .evidence import (
    SPECIALIST_CONFIDENCE, ApprovedFacts, EvidenceError, EvidenceSource, encode_evidence_json,
    serialize_decision_store, validate_evidence_store, validate_specialist_records,
)
from .fraud import FraudConfig, reuse_observations, score_fraud
from .models import Issue
from .specialists.form import form_fields
from .specialists.audio import valid_segment


@dataclass(frozen=True)
class DecisionAuthority:
    snapshot_sha256: str
    audit_sha256: str


def decision_authority(snapshot: bytes, store: dict) -> DecisionAuthority:
    return DecisionAuthority(hashlib.sha256(snapshot).hexdigest(),
                             hashlib.sha256(encode_evidence_json(store, sort_keys=True).encode()).hexdigest())


@dataclass(frozen=True)
class AnalysisExecution:
    status: str
    validated_evidence_store: dict | None = None
    issues: tuple[Issue, ...] = ()
    decision_context: dict | None = None
    decision_snapshot: bytes | None = None
    decision_authority: DecisionAuthority | None = None


CONTRACT_STATUSES = {
    "unresolved_policy", "conflicting_policy_terms", "catalog_invalid", "policy_version_missing",
    "no_matching_contract_version", "retrieval_configuration_invalid", "unresolved_applicability", "retrieved",
}
MONEY = r"[0-9]{1,9}\.[0-9]{2}"


def valid_draft_record(item: dict, claim_id: str) -> bool:
    source_type, basis, method = item["source_type"], item.get("confidence_basis"), item.get("extraction_method")
    digest = item.get("attachment_sha256")
    identity = encode_evidence_json([
        claim_id, item.get("producer"), item.get("source_ref"), method, digest,
        item["confidence"], item.get("attributes"),
    ], sort_keys=True)
    return (
        item.get("claim_id") == claim_id and bool(item.get("source_ref", "").strip())
        and source_type in {"form", "image", "pdf", "audio"}
        and SPECIALIST_CONFIDENCE.get(method) == (source_type, item.get("producer"), basis)
        and (basis != "literal_observation" or item["confidence"] == 1.0)
        and (source_type == "form" or isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None)
        and item["evidence_id"] == "ev-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
    )


def authorized_draft(records: list[dict], plan) -> bool:
    fields = form_fields(plan.claim)
    attachments = {quote(item.source_ref): item for item in plan.claim.attachments}
    for row in records:
        if not valid_draft_record(row, plan.claim_id):
            return False
        if row["source_type"] == "form":
            if fields.get(row["source_ref"]) != row["attributes"]:
                return False
            continue
        ref, separator, locator = row["source_ref"].partition("#")
        attachment = attachments.get(ref)
        method = row["extraction_method"]
        if not separator or not locator or attachment is None or (
            attachment.role != row["producer"] or row["attachment_sha256"] != attachment.sha256
        ):
            return False
        if method == "synthetic_svg_metadata" and (
            not plan.official_fixture or attachment.media_type != "image/svg+xml"
        ):
            return False
        if method in {"raster_preprocessing", "vehicle_detector"} and attachment.media_type == "image/svg+xml":
            return False
        if method == "txt_field" and attachment.media_type != "text/plain":
            return False
        if method in {"pdf_text", "pdf_ocr"} and attachment.media_type != "application/pdf":
            return False
        if method == "whisper_segment" and (
            attachment.media_type != "audio/wav" or not valid_segment(locator, row["attributes"])
            or row["confidence"] != (0.0 if row["attributes"]["uncertain"] else 1.0)
        ):
            return False
    return True


def validate_contract(store: dict, comparison, records: list[dict]) -> None:
    contract = store["contract"]
    context = contract["policy"]
    if contract["status"] not in CONTRACT_STATUSES:
        raise EvidenceError("invalid_analysis", "Unrecognized contract status.")
    if context is not None:
        if not re.fullmatch(MONEY, context["deductible_eur"]):
            raise EvidenceError("invalid_provenance", "Invalid registry deductible.")
        for key in ("effective_from", "effective_to"):
            term = context[key]
            if term is not None and date.fromisoformat(term).isoformat() != term:
                raise EvidenceError("invalid_provenance", "Invalid registry date.")
    by_id = {item["evidence_id"]: item for item in records}
    policy_rows = [row for row in records if row["producer"] == "policy_registry"]
    expected_policy = policy_evidence(store["claim_id"], context,
                                      context["version_basis"] == "synthetic_policy_fingerprint") if context else []
    expected_ids = {row["attributes"]["policy_field"]: row["evidence_id"] for row in expected_policy}
    if policy_rows != expected_policy or contract["policy_evidence_ids"] != expected_ids:
        raise EvidenceError("invalid_provenance", "Policy facts do not match their registry evidence.")

    registered, mandatory = set(), set()
    required = contract_topics(comparison)
    for match in contract["retrieval"]:
        record = by_id.get(match["evidence_id"])
        if record is None or record.get("producer") != "contract_rag" or context is None:
            raise EvidenceError("invalid_provenance", "A retrieval entry lacks contract evidence.")
        attrs = record["attributes"]
        if (
            attrs["clause_id"] != match["clause_id"] or attrs["topic"] != match["topic"]
            or attrs["policy_version"] != context["policy_version"] or attrs["policy_id"] != context["policy_id"]
            or attrs["policy_source_ref"] != context["policy_source_ref"]
            or attrs["contract_sha256"] != contract["contract_sha256"]
            or match["evidence_id"] in registered or match["topic"] not in required
            or match["evidence_id"] != clause_evidence_id(store["claim_id"], record["source_ref"], attrs)
            or attrs["binding"] != match["binding"] or record["extraction_method"] != "contract_clause"
            or record["confidence_basis"] != "literal_observation" or record["confidence"] != 1.0
        ):
            raise EvidenceError("invalid_provenance", "Retrieved clause does not match its policy binding.")
        if match["binding"] == "mandatory":
            if match["topic"] in mandatory or match["engine"] != "catalog_binding" or match["score"] is not None:
                raise EvidenceError("invalid_analysis", "Mandatory binding is ambiguous or ranked.")
            if attrs["decision_rule"] not in (None, DECISION_RULES[match["topic"]]):
                raise EvidenceError("invalid_analysis", "Decision rule does not match the approved topic.")
            mandatory.add(match["topic"])
        elif match["binding"] != "supplemental" or attrs["decision_rule"] is not None:
            raise EvidenceError("invalid_analysis", "Invalid clause binding type.")
        registered.add(match["evidence_id"])
    if registered != set(by_id) - set(expected_ids.values()):
        raise EvidenceError("invalid_provenance", "The store contains unregistered contract evidence.")
    missing = [topic for topic in required if topic not in mandatory]
    issues = contract["binding_issues"]
    if set(issues) != (set(missing) if "contract_sha256" in contract else set()) or any(
        reason not in {"conflicting_bindings", "missing_or_unsupported_binding"} for reason in issues.values()
    ):
        raise EvidenceError("invalid_analysis", "Binding failures do not match the unresolved topics.")
    event_resolved = comparison.event in {"collision", "mechanical_failure"}
    condition_issues = unresolved_policy_conditions(context) if context else []
    resolved = bool(context and event_resolved and required and not missing and not contract.get("unsupported_clause_ids")
                    and not condition_issues)
    if (
        contract["required_topics"] != list(required) or contract["missing_topics"] != missing
        or contract["applicability_status"] != ("bound" if resolved else "unresolved")
        or contract["policy_condition_issues"] != condition_issues
        or contract["event_resolved"] != event_resolved
        or resolved != (contract["status"] == "retrieved")
    ):
        raise EvidenceError("invalid_analysis", "Contract applicability does not match mandatory evidence.")


def validate_reuse(comparison, entries: list[dict], trusted_reuse) -> None:
    if trusted_reuse is not None and entries != trusted_reuse:
        raise EvidenceError("invalid_analysis", "Reuse facts do not match the verified batch.")
    estimates = {estimate.digest: estimate for estimate in comparison.relevant_documents}
    seen = set()
    for entry in entries:
        digest = entry["digest"]
        if (
            digest not in estimates or digest in seen or type(entry["independently_supported"]) is not bool
            or type(entry["relevant_peer_count"]) is not int or not 1 <= entry["relevant_peer_count"] <= 99
        ):
            raise EvidenceError("invalid_provenance", "Reuse reference is outside the relevant document scope.")
        seen.add(digest)
        if entry["independently_supported"] and trusted_reuse is None:
            raise EvidenceError("invalid_provenance", "Weighted reuse requires verified batch corroboration.")
        local_ids = [row["evidence_id"] for row in estimates[digest].records]
        if not entry["independently_supported"] and entry["evidence_ids"] != local_ids:
            raise EvidenceError("invalid_provenance", "Reuse advisory cites unrelated records.")


def validate_analysis_store(
    store: dict, *, config: FraudConfig | None = None, trusted_reuse=None, trusted_contract=None,
    trusted_document_failures: int | None = None, trusted_audio_failures: int | None = None,
):
    validate_evidence_store(store)
    config = config or FraudConfig()
    claim_id = store["claim_id"]
    records = [row for row in store["evidences"] if row["source_type"] != "contract"]
    clauses = [row for row in store["evidences"] if row["source_type"] == "contract"]
    try:
        if any(not valid_draft_record(item, claim_id) for item in records):
            raise EvidenceError("invalid_provenance", "Specialist evidence identity or source is invalid.")
        if any(row.get("claim_id") != claim_id for row in clauses):
            raise EvidenceError("invalid_provenance", "Contract evidence is outside the active dossier.")
        if trusted_contract is not None and (store["contract"], clauses) != trusted_contract:
            raise EvidenceError("invalid_provenance", "Contract output does not match the trusted edition.")
        failures = store.get("document_failures", 0)
        if type(failures) is not int or failures < 0 or (
            trusted_document_failures is not None and failures != trusted_document_failures
        ):
            raise EvidenceError("invalid_analysis", "Document failure status is inconsistent.")
        audio_failures = store.get("audio_failures", 0)
        if type(audio_failures) is not int or audio_failures < 0 or (
            trusted_audio_failures is not None and audio_failures != trusted_audio_failures
        ):
            raise EvidenceError("invalid_analysis", "Audio failure status is inconsistent.")
        comparison = compare_observations(records, config, failures, audio_failures)
        validate_contract(store, comparison, clauses)
        reuse = store["reuse_observations"]
        validate_reuse(comparison, reuse, trusted_reuse)
        ids = {row["evidence_id"] for row in store["evidences"]}
        for group in (store["fraud"]["signal_details"], store["consistency"]["findings"], reuse):
            if any(ref not in ids for item in group for ref in item["evidence_ids"]):
                raise EvidenceError("invalid_provenance", "An analysis finding references unapproved evidence.")
        if store["fraud"] != score_fraud(comparison, reuse, config):
            raise EvidenceError("invalid_analysis", "Fraud assessment is unsupported by the observations.")
        if store["consistency"] != audit_consistency(comparison, store["contract"], clauses, reuse):
            raise EvidenceError("invalid_analysis", "Consistency assessment is unsupported by the observations.")
        return comparison
    except EvidenceError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError) as error:
        raise EvidenceError("invalid_analysis", "Structured analysis results are invalid.") from error


DATE_FIELDS = {"incident_date", "estimate_date", "effective_from", "effective_to"}
AMOUNT_FIELDS = {"declared_amount_eur", "repair_total_eur", "deductible_eur", "declared_deductible_eur"}


def safe_decision_attributes(record: dict, approved: dict) -> dict:
    result = {}
    for key, value in approved.items():
        if key in DATE_FIELDS | AMOUNT_FIELDS and type(value) is str:
            pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}" if key in DATE_FIELDS else MONEY
            if re.fullmatch(pattern, value):
                result[key] = value
        elif key == "declared_at" and type(value) is str and datetime.fromisoformat(value).isoformat() == value:
            result[key] = value
        elif key == "incident_type" and record["source_type"] == "form":
            result[key] = normalize_incident_type(value)
        elif key == "incident_description" and record["source_type"] == "form":
            interpretation = interpret_narrative(value, record["evidence_id"])
            facts = asdict(interpretation)
            facts["damage"] = list(facts["damage"])
            facts.pop("reported_damage_types")
            result["narrative_interpretation"] = facts
            result["narrative_event"] = ("collision" if interpretation.collision == "affirmed" else
                                         "mechanical_failure" if interpretation.mechanical == "affirmed" else "unresolved")
        elif key == "repair_item" and record["source_type"] == "pdf":
            text, amount = value.rsplit(" | ", 1)
            result["item_cents"] = int(Decimal(amount) * 100)
            components = scope_observations(text)
            if len(components) == 1:
                result["priced_component"] = asdict(components[0])
        elif key == "repair_scope" and record["source_type"] == "pdf":
            result["has_repair_scope"] = True
            result["declared_components"] = [asdict(part) for part in scope_observations(value)]
        elif record["source_type"] == "contract" and key == "topic" and value in TOPIC_QUERIES:
            # Validation binds this enum to the independently resolved catalog entry.
            result[key] = value
        elif record["source_type"] == "contract" and key == "binding" and value in ("mandatory", "supplemental"):
            result[key] = value
        elif record["source_type"] == "contract" and key == "decision_rule" and value in DECISION_RULES.values():
            result[key] = value
        elif record["source_type"] == "contract" and key == "policy_field" and value in (
            "coverage", "deductible_eur", "effective_from", "effective_to",
        ):
            result[key] = value
        elif key in {"image_width", "image_height", "source_width", "source_height"} and type(value) is int:
            result[key] = value
        elif key == "box_xyxy" and type(value) is list and len(value) == 4 and all(
            type(coordinate) in (float, int) for coordinate in value
        ):
            result[key] = value
    return result


def decision_sections(store: dict, comparison) -> dict:
    fraud = store["fraud"]
    audit = store["consistency"]
    contract = store["contract"]
    policy = contract["policy"]
    approved_policy = None
    if policy is not None:
        labels = [item.strip().casefold() for item in policy["coverage"]]
        coverage = [COVERAGE_CODES[item] for item in labels if item in COVERAGE_CODES]
        approved_policy = {
            "edition_id": decision_policy_edition_id(policy, contract.get("contract_sha256")),
            "coverage": coverage, "unmapped_coverage_count": len(policy["coverage"]) - len(coverage),
            "deductible_eur": policy["deductible_eur"], "effective_from": policy["effective_from"],
            "effective_to": policy["effective_to"], "evidence_ids": contract["policy_evidence_ids"],
        }
    return {
        "incident": {
            "event": comparison.event,
            "event_evidence_id": comparison.event_record["evidence_id"] if comparison.event_record else None,
            "date_evidence_id": comparison.incident["evidence_id"] if comparison.incident else None,
        },
        "estimate_evidence_groups": [
            [row["evidence_id"] for row in estimate.records] for estimate in comparison.relevant_documents
            if estimate.digest in comparison.repair_proofs
        ],
        "repair_proofs": {digest: asdict(proof) for digest, proof in comparison.repair_proofs.items()},
        "contract": {
            "status": contract["status"], "applicability_status": contract["applicability_status"],
            "policy": approved_policy, "required_topics": contract["required_topics"],
            "missing_topics": contract["missing_topics"], "binding_issues": contract["binding_issues"],
            "policy_condition_issues": contract["policy_condition_issues"],
            "event_resolved": contract["event_resolved"],
            "mandatory_evidence_ids": [item["evidence_id"] for item in contract["retrieval"]
                                       if item["binding"] == "mandatory"],
        },
        "fraud": {
            **{key: fraud[key] for key in (
                "decision_risk_score", "score_basis", "risk_level", "assessment_status",
                "assessed_dimensions", "unassessed_dimensions", "confirmed_fraud", "review_threshold",
            )},
            "score": fraud["decision_risk_score"], "contribution_total": fraud["score"],
            "signals": [item["code"] for item in fraud["signal_details"]],
            "signal_details": [
                {**{key: item[key] for key in ("code", "weight", "contribution", "evidence_ids")},
                 "details": decision_numeric_details(item.get("context", {}))}
                for item in fraud["signal_details"]
            ],
        },
        "consistency": {
            "status": audit["status"], "issues": [item["code"] for item in audit["findings"]],
            "findings": [
                {**{key: item[key] for key in ("code", "kind", "material", "evidence_ids")},
                 "details": decision_numeric_details(item["details"])}
                for item in audit["findings"]
            ],
        },
    }


def decision_numeric_details(details: dict) -> dict:
    numbers = {key: details[key] for key in ("days", "relevant_peer_count", "document_failures", "audio_failures")
               if type(details.get(key)) is int}
    numbers.update({
        key: details[key] for key in ("difference_eur", "declared_amount_eur", "repair_total_eur")
        if type(details.get(key)) is str and re.fullmatch(MONEY, details[key])
    })
    if details.get("field") in {"estimate_date", "repair_total_eur"}:
        numbers["field"] = details["field"]
    return numbers


def prepare_decision_snapshot(
    store: dict, config: FraudConfig, reuse: list[dict], trusted_contract, grounded_records: list[dict],
    *, trusted_document_failures: int | None = None, trusted_audio_failures: int | None = None,
) -> bytes:
    claim_id = store["claim_id"]
    approved_records = [*grounded_records, *trusted_contract[1]]
    sources = {
        row["evidence_id"]: EvidenceSource(claim_id, row["source_type"], row["producer"],
                                         row["extraction_method"], row["confidence_basis"], row.get("attachment_sha256"))
        for row in approved_records
    }
    approvals = {
        row["evidence_id"]: ApprovedFacts(claim_id, row["source_ref"], row["producer"], row["attributes"])
        for row in approved_records
    }
    return serialize_decision_store(
        store, claim_id=claim_id, sources=sources, approved_facts=approvals, config=config,
        trusted_reuse=reuse, trusted_contract=trusted_contract,
        trusted_document_failures=trusted_document_failures, trusted_audio_failures=trusted_audio_failures,
    )


def prepare_decision_context(store: dict, config: FraudConfig, reuse: list[dict], trusted_contract,
                             grounded_records: list[dict]) -> dict:
    return json.loads(prepare_decision_snapshot(store, config, reuse, trusted_contract, grounded_records))


def document_failure_count(plan, execution) -> int:
    failures = sum(len(stage.issues) for stage in execution.stages
                   if stage.specialist == "document" and stage.status in {"partial", "failed"})
    # Intake failures do not always retain the rejected attachment's modality.
    return failures + sum(issue.field.startswith("attachments[") and issue.code != "duplicate_attachment"
                          for issue in plan.issues)


def analyze_batch(
    plans, executions, *, catalog=None, options: ContractOptions = ContractOptions(),
    fraud_config: FraudConfig | None = None, semantic=None, catalog_invalid: bool = False,
) -> tuple[AnalysisExecution, ...]:
    config = fraud_config or FraudConfig()
    pairs = list(zip(plans, executions, strict=True))
    comparisons = {}
    document_failures = {}
    audio_failures = {}
    for plan, execution in pairs:
        claim, draft = plan.claim, execution.evidence_store_draft
        if claim is None or draft is None:
            continue
        try:
            if draft["claim_id"] != claim.claim_id or draft["domain"] != claim.domain:
                continue
            validate_specialist_records(draft["evidences"])
            if authorized_draft(draft["evidences"], plan):
                failures = document_failure_count(plan, execution)
                unprocessed_audio = sum(len(stage.issues) for stage in execution.stages
                                        if stage.specialist == "audio" and stage.status in {"partial", "failed"})
                comparisons[claim.claim_id] = compare_observations(draft["evidences"], config, failures, unprocessed_audio)
                document_failures[claim.claim_id] = failures
                audio_failures[claim.claim_id] = unprocessed_audio
        except (EvidenceError, KeyError, TypeError, ValueError, ArithmeticError):
            continue
    fixtures = {plan.claim_id for plan in plans if plan.official_fixture}
    reused = reuse_observations(comparisons, fixtures)
    fixture = None
    if fixtures:
        try:
            fixture = fixture_corpus()
        except (OSError, ValueError):
            pass
    results = []
    for plan, execution in pairs:
        claim, draft = plan.claim, execution.evidence_store_draft
        if claim is None or draft is None:
            results.append(AnalysisExecution("not_run"))
            continue
        comparison = comparisons.get(claim.claim_id)
        if comparison is None:
            results.append(AnalysisExecution(
                "invalid_output", issues=(Issue("invalid_provenance", "analysis", "Specialist draft is invalid."),)
            ))
            continue
        try:
            clauses, contract = contract_records(
                claim, contract_topics(comparison), options, official_fixture=plan.official_fixture,
                catalog=catalog or {}, fixture=fixture, semantic=semantic,
                configuration_error=fixture is None if plan.official_fixture else catalog_invalid,
                event_resolved=comparison.event in {"collision", "mechanical_failure"},
            )
            reuse = reused[claim.claim_id]
            trusted_contract = deepcopy((contract, clauses))
            store = {
                **draft, "evidences": [*draft["evidences"], *clauses],
                "contract": contract, "fraud": score_fraud(comparison, reuse, config),
                "consistency": audit_consistency(comparison, contract, clauses, reuse), "reuse_observations": reuse,
                "document_failures": document_failures[claim.claim_id],
            }
            if audio_failures[claim.claim_id]:
                store["audio_failures"] = audio_failures[claim.claim_id]
            snapshot = prepare_decision_snapshot(store, config, reuse, trusted_contract, draft["evidences"],
                                                 trusted_document_failures=document_failures[claim.claim_id],
                                                 trusted_audio_failures=audio_failures[claim.claim_id])
            authority = decision_authority(snapshot, store)
        except (EvidenceError, AttributeError, KeyError, TypeError, ValueError, ArithmeticError) as error:
            code = error.code if isinstance(error, EvidenceError) else "analysis_failed"
            results.append(AnalysisExecution(
                "invalid_output", issues=(Issue(code, "analysis", "Analysis inputs or output were invalid."),)
            ))
        else:
            results.append(AnalysisExecution("validated", store, decision_context=json.loads(snapshot),
                                             decision_snapshot=snapshot, decision_authority=authority))
    return tuple(results)
