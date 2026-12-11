import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal

from .claim_semantics import (
    MECHANICAL_PARTS, POSITIONS, SIDES, Narrative, compare_scope, interpret_narrative, normalized, scope_observations,
    scope_parts,
)
from .contracts import COVERAGE_CODES
from .fraud import FraudConfig
from .retrieval import tokens


DOCUMENT_METHODS = {"txt_field", "pdf_text", "pdf_ocr"}
DIRECTION_WORDS = SIDES | POSITIONS
AXES = ({"left", "right"}, {"front", "rear"})


@dataclass(frozen=True)
class Finding:
    code: str
    kind: str
    message: str
    evidence_ids: list[str] = field(default_factory=list)
    material: bool = False
    details: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Estimate:
    digest: str
    records: list[dict]


@dataclass(frozen=True)
class RepairProof:
    components: list[dict]
    eligible_ids: list[str]
    itemized: bool


@dataclass
class Comparison:
    event: str
    event_record: dict | None
    incident: dict | None
    findings: list[Finding]
    relevant_documents: list[Estimate]
    comparable_estimate: bool
    comparable_chronology: bool = False
    comparable_damage: bool = False
    repair_proofs: dict[str, RepairProof] = field(default_factory=dict)


def values(records: list[dict], attribute: str) -> list[tuple[str, dict]]:
    return [(row["attributes"][attribute], row) for row in records if attribute in row["attributes"]]


def first(records: list[dict], attribute: str) -> tuple[str | None, dict | None]:
    return next(iter(values(records, attribute)), (None, None))


def finding(code: str, kind: str, message: str, *records: dict | None, material: bool = False, **details) -> Finding:
    ids = list(dict.fromkeys(row["evidence_id"] for row in records if row is not None))
    return Finding(code, kind, message, ids, material, details)


def reported_event(forms: list[dict], interpretation: Narrative) -> tuple[str, dict | None, Finding | None]:
    declared, record = first(forms, "incident_type")
    _, narrative = first(forms, "incident_description")
    collision, mechanical = interpretation.collision, interpretation.mechanical
    if collision == "contradictory":
        return "unresolved", record or narrative, finding(
            "event_narrative_uncertain", "uncertain", "The narrative reports competing event explanations.",
            record, narrative, material=True,
        )
    inferred = "collision" if collision == "affirmed" else "mechanical_failure" if mechanical == "affirmed" else "unsupported"
    if declared is not None:
        event = normalize_incident_type(declared)
        if event == "unsupported":
            return "unsupported", record, None
        if (event == "collision" and collision == "denied") or inferred not in {"unsupported", event}:
            return "unresolved", record, finding(
                "event_narrative_conflict", "contradiction", "Declared event type conflicts with its narrative.",
                record, narrative, material=True,
            )
    else:
        event = inferred
    if interpretation.unresolved_clauses or inferred == "unsupported":
        return event, record or narrative, finding(
            "event_narrative_uncertain", "uncertain", "The declared event lacks complete positive narrative support.",
            record, narrative, material=True,
        )
    return event, record or narrative, None


def normalize_incident_type(value: str) -> str:
    event = "_".join(tokens(value))
    if event in {"collision", "impact", "accident_collision"}:
        return "collision"
    if event in {"mechanical_failure", "panne_mecanique", "engine_failure"}:
        return "mechanical_failure"
    return "unsupported"


def directions(text: str) -> set[str]:
    words = set(tokens(text))
    if words & {"not", "no", "without", "sans", "aucun", "aucune", "pas"}:
        return set()
    return {DIRECTION_WORDS[word] for word in words if word in DIRECTION_WORDS}


def opposite_zones(first_text: str, second_text: str) -> bool:
    if not comparable_zones(first_text, second_text):
        return False
    left, right = directions(first_text), directions(second_text)
    for first_side, second_side in (("left", "right"), ("front", "rear")):
        axis = {first_side, second_side}
        first_zone, second_zone = left & axis, right & axis
        if len(first_zone) == len(second_zone) == 1 and first_zone != second_zone:
            return True
    return False


def repair_proof(estimate: Estimate, interpretation: Narrative) -> tuple[RepairProof | None, list[str]]:
    items = values(estimate.records, "repair_item")
    sources = items or values(estimate.records, "repair_scope")
    components, relations = [], []
    for text, row in sources:
        amount = None
        if items:
            text, raw_amount = text.rsplit(" | ", 1)
            amount = int(Decimal(raw_amount) * 100)
        parsed = scope_observations(text, evidence_id=row["evidence_id"], amount_cents=amount)
        if not parsed or (items and len(parsed) != 1):
            relations.append("unresolved")
            continue
        for component in parsed:
            relation = compare_scope(component, interpretation)
            relations.append(relation)
            components.append({**asdict(component), "incident_relationship": relation})
    eligible = list(dict.fromkeys(row["evidence_id"] for row in components if row["incident_relationship"] == "matched"))
    if not eligible or interpretation.damage_relation != "associated":
        return None, relations
    if items:
        totals = {int(Decimal(total) * 100) for total, _ in values(estimate.records, "repair_total_eur")}
        supported = set(relations) <= {"matched", "unrelated"} and totals == {sum(row["amount_cents"] for row in components)}
        if not supported:
            return None, [*relations, "unreconciled_items"]
    elif set(relations) != {"matched"} or (
        interpretation.lateral and not interpretation.damage and len({row["side"] for row in components}) != 1
    ):
        return None, relations
    return RepairProof(components, eligible, bool(items)), relations


def examine_estimate(
    estimate: Estimate, comparison: Comparison, stated_amount: tuple, description: tuple,
    interpretation: Narrative,
) -> bool:
    rows = estimate.records
    scope, scope_row = first(rows, "repair_scope")
    scope_row = scope_row or first(rows, "repair_item")[1]
    scopes = values(rows, "repair_scope")
    if len({tuple(tokens(value)) for value, _ in scopes}) > 1:
        comparison.findings.append(finding(
            "estimate_relevance_uncertain", "uncertain", "The estimate gives multiple candidate repair scopes.",
            *(row for _, row in scopes), material=True,
        ))
        return False
    stated_event = comparison.event
    parts = scope_parts(" ".join([scope or "", *(value.split(" | ")[0] for value, _ in values(rows, "repair_item"))]))
    bodywork, mechanical = bool(parts - MECHANICAL_PARTS), bool(parts & MECHANICAL_PARTS)
    has_items = bool(values(rows, "repair_item"))
    if (stated_event == "mechanical_failure" and bodywork and not mechanical) or (
        stated_event == "collision" and mechanical and not bodywork
    ):
        comparison.findings.append(finding(
            "unrelated_repair_scope", "irrelevant",
            "The reported event and repair scope concern different kinds of damage.",
            comparison.event_record, scope_row,
        ))
        return False
    if bodywork and mechanical and not has_items:
        comparison.findings.append(finding(
            "estimate_relevance_uncertain", "uncertain", "The estimate mixes bodywork and mechanical repair.",
            comparison.event_record, scope_row, material=True,
        ))
        return False
    if not (stated_event == "collision" and bodywork or stated_event == "mechanical_failure" and mechanical):
        comparison.findings.append(finding(
            "estimate_relevance_uncertain", "uncertain",
            "Available fields do not link this estimate to the reported event type.",
            comparison.event_record, scope_row or rows[0], material=True,
        ))
        return False
    declared_description, description_row = description
    proof, relations = repair_proof(estimate, interpretation) if stated_event == "collision" else (None, [])
    generic_damage = re.search(r"\b(?:damage (?:reported|observed)|(?:reported|observed) damage|vehicle damaged|"
                               r"(?:dommages|degats) (?:signales|constates))\b", normalized(declared_description or ""))
    # A submitted bodywork quote may support triage of an explicitly described generic loss.
    # Part-level conflict or an unverified item mix disqualifies it from amount and date signals.
    generic_relevance = (stated_event == "collision" and interpretation.language == "en_fr"
                         and interpretation.damage_relation == "unresolved"
                         and not interpretation.damage and not interpretation.lateral
                         and generic_damage and bool(relations) and set(relations) == {"missing"})
    mechanical_relevance = stated_event == "mechanical_failure" and bool(parts & scope_parts(declared_description or ""))
    if proof:
        comparison.repair_proofs[estimate.digest] = proof
    elif stated_event == "collision":
        if "conflicting" in relations:
            comparison.findings.append(finding(
                "damage_zone_conflict", "contradiction", "The reported and estimated attributes conflict for the same part.",
                description_row, scope_row, material=True,
            ))
        comparison.findings.append(finding(
            "estimate_incident_link_unverified", "uncertain",
            "The submitted estimate has no complete repair-scope and amount linkage.",
            description_row, scope_row, material=True,
        ))
    if proof is None and not generic_relevance and not mechanical_relevance:
        return False
    comparison.relevant_documents.append(estimate)
    for key in ("repair_total_eur", "estimate_date"):
        candidates = values(rows, key)
        if len({value for value, _ in candidates}) > 1:
            comparison.findings.append(finding(
                "conflicting_estimate_values", "uncertain", "The same estimate has multiple candidate values.",
                *(item for _, item in candidates), material=True, field=key,
            ))
    totals, dates = values(rows, "repair_total_eur"), values(rows, "estimate_date")
    declared_amount, amount_row = stated_amount
    comparable = False
    if declared_amount is not None and len({value for value, _ in totals}) == 1:
        total, total_row = totals[0]
        declared, quote = Decimal(declared_amount), Decimal(total)
        difference = abs(declared - quote)
        comparable = True
        mixed_items = proof is not None and any(row["incident_relationship"] != "matched" for row in proof.components)
        if difference and not mixed_items:
            comparison.findings.append(finding(
                "amount_discrepancy", "uncertain", "Declared and documented estimates differ.",
                amount_row, total_row, material=True, difference_eur=str(difference),
                declared_amount_eur=declared_amount, repair_total_eur=total,
            ))
        if difference and mixed_items:
            comparison.findings.append(finding("estimate_gross_mismatch", "uncertain",
                                                "The declared amount does not reconcile to the itemized quote.",
                                                amount_row, total_row, material=True))
    if comparison.incident is not None and len({value for value, _ in dates}) == 1:
        estimate_date, estimate_row = dates[0]
        incident_date = comparison.incident["attributes"]["incident_date"]
        days = (date.fromisoformat(incident_date) - date.fromisoformat(estimate_date)).days
        if days > 0:
            comparison.findings.append(finding(
                "estimate_precedes_incident", "contradiction", "Relevant repair estimate predates the reported incident.",
                comparison.incident, estimate_row, material=True, days=days,
            ))
    if scope and declared_description and comparable_zones(scope, declared_description):
        comparison.comparable_damage = True
    return comparable


def comparable_zones(left: str, right: str) -> bool:
    left_parts, right_parts = scope_parts(left), scope_parts(right)
    if left_parts and right_parts and left_parts != right_parts:
        return False
    return any(directions(left) & axis and directions(right) & axis
               for axis in ({"left", "right"}, {"front", "rear"}))


def compare_observations(records: list[dict], config: FraudConfig, document_failures: int = 0) -> Comparison:
    forms = [row for row in records if row.get("extraction_method") == "form_field"]
    description = first(forms, "incident_description")
    interpretation = interpret_narrative(description[0] or "", description[1]["evidence_id"] if description[1] else None)
    event, event_row, event_conflict = reported_event(forms, interpretation)
    incident_date, incident = first(forms, "incident_date")
    comparison = Comparison(event, event_row, incident, [], [], False)
    findings = comparison.findings
    if event_conflict:
        findings.append(event_conflict)
    if event == "unsupported":
        findings.append(finding("unsupported_event", "uncertain", "Reported event is outside the supported rule topics.",
                                event_row, material=True))
    declared_at, declared_row = first(forms, "declared_at")
    if declared_at and incident_date and datetime.fromisoformat(declared_at).date() < date.fromisoformat(incident_date):
        findings.append(finding("declared_before_incident", "contradiction", "Form timestamp predates its incident date.",
                                declared_row, incident, material=True))
    documents: dict[str, list[dict]] = {}
    synthetic_images: dict[str, dict] = {}
    detector_regions = []
    raster_rows = []
    if interpretation.damage_relation == "pre_existing":
        findings.append(finding("preexisting_damage_reported", "uncertain",
                                "The narrative mentions prior damage and eligibility needs review.",
                                description[1], material=True))
    if interpretation.damage_relation == "denied":
        findings.append(finding("incident_damage_denied", "uncertain",
                                "The narrative denies damage in the claimed incident or disputes its scope.",
                                description[1], material=True))
    if document_failures:
        findings.append(finding("document_extraction_incomplete", "missing",
                                "At least one submitted document could not be fully processed.",
                                material=True, document_failures=document_failures))
    for record in records:
        method = record.get("extraction_method")
        digest = record.get("attachment_sha256")
        if method in DOCUMENT_METHODS and digest:
            if method == "pdf_ocr" and record["confidence"] < config.ocr_min_confidence:
                findings.append(finding("low_ocr_confidence", "uncertain", "OCR field was excluded from comparisons.",
                                        record, material=True))
                continue
            documents.setdefault(digest, []).append(record)
        if method == "synthetic_svg_metadata":
            synthetic_images.setdefault(digest or record["source_ref"], record)
        if method == "raster_preprocessing":
            raster_rows.append(record)
        if method == "vehicle_detector":
            label = record["attributes"].get("damage_label", "")
            if record["confidence"] < config.detector_min_confidence:
                findings.append(finding("low_detector_score", "uncertain", "Detector region was excluded from comparisons.",
                                        record))
            else:
                detector_regions.append((label, record))
                if description[0] and comparable_zones(label, description[0]):
                    comparison.comparable_damage = True
                if description[0] and opposite_zones(label, description[0]):
                    findings.append(finding("damage_zone_conflict", "contradiction",
                                            "Form and detector label indicate opposing damage zones.",
                                            description[1], record, material=True))
                elif not directions(label):
                    findings.append(finding("detector_zone_unresolved", "uncertain",
                                            "Detector label does not identify a vehicle-side zone.", record))
    if synthetic_images:
        findings.append(finding("synthetic_image_metadata", "uncertain",
                                "Synthetic illustrations provide metadata only, without a detector finding.",
                                *synthetic_images.values()))
    for digest, rows in documents.items():
        if examine_estimate(Estimate(digest, rows), comparison, first(forms, "declared_amount_eur"), description,
                            interpretation):
            comparison.comparable_estimate = True
    for estimate in comparison.relevant_documents:
        scope, scope_row = first(estimate.records, "repair_scope")
        for label, region in detector_regions:
            if scope and comparable_zones(label, scope):
                comparison.comparable_damage = True
            if scope and opposite_zones(label, scope):
                findings.append(finding("damage_zone_conflict", "contradiction",
                                        "Repair scope and detector label indicate opposing damage zones.",
                                        scope_row, region, material=True))
        if not values(estimate.records, "estimate_date"):
            findings.append(finding("missing_estimate_date", "missing", "Relevant estimate date was not established.",
                                    estimate.records[0], material=event == "collision"))
    if comparison.relevant_documents:
        comparison.comparable_chronology = comparison.incident is not None and all(
            len({value for value, _ in values(estimate.records, "estimate_date")}) == 1
            for estimate in comparison.relevant_documents
        )
        if comparison.incident is None:
            findings.append(finding("missing_incident_date", "missing", "The incident date was not established.",
                                    event_row, material=True))
        if any(len({value for value, _ in values(estimate.records, "repair_total_eur")}) != 1
               for estimate in comparison.relevant_documents):
            comparison.comparable_estimate = False
    totals = [entry for estimate in comparison.relevant_documents for entry in values(estimate.records, "repair_total_eur")]
    if len(comparison.relevant_documents) > 1 and len({amount for amount, _ in totals}) > 1:
        comparison.comparable_estimate = False
        findings.append(finding("competing_estimates", "uncertain", "Relevant documents provide competing estimates.",
                                *(row for _, row in totals), material=True))
    if not any(row["source_type"] == "image" for row in records):
        findings.append(finding("missing_image_observation", "missing", "No image observation was available."))
    elif raster_rows and not detector_regions:
        findings.append(finding("damage_inference_unavailable", "uncertain",
                                "Raster geometry provides no accepted damage-zone inference.", *raster_rows))
    if event == "collision" and not comparison.relevant_documents:
        findings.append(finding("missing_relevant_estimate", "missing", "No relevant repair estimate was established.",
                                event_row, material=True))
    elif event == "collision" and not comparison.comparable_estimate:
        findings.append(finding("estimate_amount_unresolved", "uncertain", "No single comparable repair total was established.",
                                event_row, material=True))
    return comparison


def contract_topics(comparison: Comparison) -> tuple[str, ...]:
    topics = []
    if comparison.event == "collision":
        topics.extend(("collision_coverage", "deductible"))
    if comparison.event == "mechanical_failure":
        topics.append("mechanical_exclusion")
    if comparison.event == "unresolved":
        topics.extend(("collision_coverage", "deductible", "mechanical_exclusion"))
    if topics or any(item.kind in {"missing", "uncertain"} and item.material for item in comparison.findings):
        topics.append("evidence_requirement")
    if any(item.kind == "contradiction" for item in comparison.findings):
        topics.append("fraud_review")
    return tuple(topics)


def audit_consistency(comparison: Comparison, contract: dict, clauses: list[dict], reuse=()) -> dict:
    findings = list(comparison.findings)
    for entry in reuse:
        if not entry["independently_supported"]:
            findings.append(Finding("unconfirmed_document_reuse", "advisory",
                                    "A shared document hash does not establish suspicious reuse.",
                                    entry["evidence_ids"], details={"relevant_peer_count": entry["relevant_peer_count"]}))
    if contract.get("applicability_status") != "bound":
        findings.append(finding("contract_unresolved", "uncertain", "Applicable contract evidence is incomplete.",
                                *clauses, material=True, contract_status=contract["status"]))
    policy = contract["policy"]
    fields = {row["attributes"]["policy_field"]: row for row in clauses
              if row.get("producer") == "policy_registry"}
    if policy is not None and comparison.event == "collision":
        coverage = {COVERAGE_CODES.get(item.strip().casefold()) for item in policy["coverage"]}
        if None in coverage:
            findings.append(finding("policy_coverage_unmapped", "uncertain", "A registry coverage code is unsupported.",
                                    fields.get("coverage"), material=True))
        elif "collision_damage" not in coverage:
            findings.append(finding(
                "collision_coverage_not_listed", "contract_condition",
                "The policy coverage list does not include collision damage.",
                comparison.event_record, fields.get("coverage"),
            ))
    if policy is not None and comparison.incident is not None:
        from_date, to_date = policy["effective_from"], policy["effective_to"]
        incident = comparison.incident["attributes"]["incident_date"]
        relevant = [row for row in clauses if row["attributes"].get("topic") == "collision_coverage"]
        if not from_date or not to_date:
            findings.append(finding("policy_dates_unverified", "uncertain", "Policy effective dates are unavailable.",
                                    comparison.incident, *relevant, material=True))
        elif not from_date <= incident <= to_date:
            findings.append(finding("outside_policy_period", "contract_condition", "Incident date is outside the policy period.",
                                    comparison.incident, fields.get("effective_from"), fields.get("effective_to"), *relevant))
    for row in clauses:
        topic = row["attributes"].get("topic")
        if row["attributes"].get("binding") != "mandatory":
            continue
        if topic == "mechanical_exclusion":
            findings.append(finding("exclusion_candidate", "contract_condition", "A mechanical-failure exclusion clause is relevant.",
                                    comparison.event_record, row))
        elif topic == "deductible":
            findings.append(finding("deductible_term", "contract_condition", "The policy has a deductible term.",
                                    row, fields.get("deductible_eur")))
    status = "consistent"
    if any(item.kind == "contradiction" and item.material for item in findings):
        status = "inconsistent"
    elif any(item.kind in {"missing", "uncertain"} and item.material for item in findings):
        status = "ambiguous"
    return {"status": status, "issues": [item.message for item in findings], "findings": [asdict(item) for item in findings]}
