import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal

from .contracts import COVERAGE_CODES
from .fraud import FraudConfig
from .retrieval import tokens


DOCUMENT_METHODS = {"txt_field", "pdf_text", "pdf_ocr"}
DIRECTION_WORDS = {
    "left": "left", "gauche": "left", "right": "right", "droite": "right",
    "front": "front", "avant": "front", "rear": "rear", "arriere": "rear",
}
BODYWORK = {"bumper", "door", "fender", "bodywork", "body", "panel", "hood", "portiere", "aile", "carrosserie", "chocs"}
MECHANICAL = {"engine", "moteur", "transmission", "clutch", "gearbox", "embrayage", "battery", "batterie"}
PARTS = {"door": "door", "portiere": "door", "bumper": "bumper", "parechocs": "bumper",
         "fender": "fender", "aile": "fender", "hood": "hood", "capot": "hood"}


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


def values(records: list[dict], attribute: str) -> list[tuple[str, dict]]:
    return [(row["attributes"][attribute], row) for row in records if attribute in row["attributes"]]


def first(records: list[dict], attribute: str) -> tuple[str | None, dict | None]:
    return next(iter(values(records, attribute)), (None, None))


def finding(code: str, kind: str, message: str, *records: dict | None, material: bool = False, **details) -> Finding:
    ids = list(dict.fromkeys(row["evidence_id"] for row in records if row is not None))
    return Finding(code, kind, message, ids, material, details)


def narrative_event(description: str) -> tuple[str, bool]:
    text = " ".join(tokens(description))
    negated = any(re.search(
        r"\b(?:without (?:any )?|no |sans (?:aucune? )?|aucun |pas |not )(?:insured )?"
        r"(?:collision|choc|impact)(?: occurred| reported| observed| assure| signale| constate)?$",
        " ".join(tokens(segment)),
    ) for segment in re.split(r"[.!?;,]", description))
    if re.match(r"^(panne mecanique|engine failure|mechanical failure)\b", text):
        return "mechanical_failure", negated
    if not negated and re.match(r"^(choc|collision|impact|lateral impact)\b", text):
        return "collision", False
    return "unsupported", negated


def reported_event(forms: list[dict]) -> tuple[str, dict | None, Finding | None]:
    declared, record = first(forms, "incident_type")
    description, narrative = first(forms, "incident_description")
    inferred, negated = narrative_event(description or "")
    if declared is not None:
        event = "_".join(tokens(declared))
        if event in {"collision", "impact", "accident_collision"}:
            event = "collision"
        elif event in {"mechanical_failure", "panne_mecanique", "engine_failure"}:
            event = "mechanical_failure"
        else:
            return "unsupported", record, None
        if (event == "collision" and negated) or inferred not in {"unsupported", event}:
            return "unresolved", record, finding(
                "event_narrative_conflict", "contradiction", "Declared event type conflicts with its narrative.",
                record, narrative, material=True,
            )
        return event, record, None
    return inferred, narrative, None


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


def examine_estimate(
    estimate: Estimate, comparison: Comparison, stated_amount: tuple, description: tuple,
) -> bool:
    rows = estimate.records
    scope, scope_row = first(rows, "repair_scope")
    scopes = values(rows, "repair_scope")
    if len({tuple(tokens(value)) for value, _ in scopes}) > 1:
        comparison.findings.append(finding(
            "estimate_relevance_uncertain", "uncertain", "The estimate gives multiple candidate repair scopes.",
            *(row for _, row in scopes), material=True,
        ))
        return False
    stated_event = comparison.event
    scope_words = set(tokens(scope or ""))
    bodywork, mechanical = bool(scope_words & BODYWORK), bool(scope_words & MECHANICAL)
    if (stated_event == "mechanical_failure" and bodywork and not mechanical) or (
        stated_event == "collision" and mechanical and not bodywork
    ):
        comparison.findings.append(finding(
            "unrelated_repair_scope", "irrelevant",
            "The reported event and repair scope concern different kinds of damage.",
            comparison.event_record, scope_row,
        ))
        return False
    if bodywork and mechanical:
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
        if difference:
            comparison.findings.append(finding(
                "amount_discrepancy", "uncertain", "Declared and documented estimates differ.",
                amount_row, total_row, material=True, difference_eur=str(difference),
                declared_amount_eur=declared_amount, repair_total_eur=total,
            ))
    if comparison.incident is not None and len({value for value, _ in dates}) == 1:
        estimate_date, estimate_row = dates[0]
        incident_date = comparison.incident["attributes"]["incident_date"]
        days = (date.fromisoformat(incident_date) - date.fromisoformat(estimate_date)).days
        if days > 0:
            comparison.findings.append(finding(
                "estimate_precedes_incident", "contradiction", "Relevant repair estimate predates the reported incident.",
                comparison.incident, estimate_row, material=True, days=days,
            ))
    declared_description, description_row = description
    if scope and declared_description and opposite_zones(scope, declared_description):
        comparison.findings.append(finding(
            "damage_zone_conflict", "contradiction", "Form and repair document describe opposing damage zones.",
            description_row, scope_row, material=True,
        ))
    if scope and declared_description and comparable_zones(scope, declared_description):
        comparison.comparable_damage = True
    return comparable


def comparable_zones(left: str, right: str) -> bool:
    def parts(text):
        return {PARTS[word] for word in tokens(text) if word in PARTS}

    left_parts, right_parts = parts(left), parts(right)
    if left_parts and right_parts and left_parts != right_parts:
        return False
    return any(directions(left) & axis and directions(right) & axis
               for axis in ({"left", "right"}, {"front", "rear"}))


def compare_observations(records: list[dict], config: FraudConfig) -> Comparison:
    forms = [row for row in records if row.get("extraction_method") == "form_field"]
    event, event_row, event_conflict = reported_event(forms)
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
    description = first(forms, "incident_description")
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
        if examine_estimate(Estimate(digest, rows), comparison, first(forms, "declared_amount_eur"), description):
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
