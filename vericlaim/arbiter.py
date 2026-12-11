import json
import re
import sys
from datetime import date
from types import MappingProxyType


MAX_CONTEXT_BYTES = 1_048_576
MAX_PROPOSAL_BYTES = 65_536
OUTCOMES = {"covered", "not_covered", "human_review"}
HEX = r"[0-9a-f]{64}"
EVIDENCE_ID = "ev-" + HEX
METHODS = {
    "form_field": ("form", "form", "literal_observation"),
    "txt_field": ("pdf", "document", "literal_observation"),
    "pdf_text": ("pdf", "document", "literal_observation"),
    "pdf_ocr": ("pdf", "document", "minimum_ocr_word_score"),
    "synthetic_svg_metadata": ("image", "image", "literal_observation"),
    "raster_preprocessing": ("image", "image", "literal_observation"),
    "vehicle_detector": ("image", "image", "detector_score"),
    "whisper_segment": ("audio", "audio", "transcript_quality_gate"),
    "contract_clause": ("contract", "contract_rag", "literal_observation"),
    "policy_registry_field": ("contract", "policy_registry", "literal_observation"),
    "synthetic_policy_field": ("contract", "policy_registry", "literal_observation"),
}
COMPONENT_FIELDS = ("part", "side", "position", "damage_type", "repair_operation")


class DecisionError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return result


def reject_constant(_):
    raise ValueError("Expected finite JSON numbers.")


def read_json(payload: bytes, limit: int):
    if type(payload) is not bytes or not 0 < len(payload) <= limit:
        raise ValueError("Invalid JSON payload size or type.")
    return json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=reject_constant)


def freeze(value):
    if type(value) is dict:
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if type(value) is list:
        return tuple(freeze(item) for item in value)
    return value


def load_context(snapshot: bytes):
    return freeze(read_json(snapshot, MAX_CONTEXT_BYTES))


def require(condition, code="invalid_decision_context"):
    if not condition:
        raise DecisionError(code)


def evidence_index(context):
    claim_id = context["claim_id"]
    policy = context["contract"]["policy"]
    require(context["domain"] == "auto" and re.fullmatch("claim:" + HEX, claim_id))
    if policy is not None:
        require(re.fullmatch(HEX, policy["edition_id"]))
    records = context["evidences"]
    require(0 < len(records) <= 2048)
    by_id = {}
    for row in records:
        ref, method = row["evidence_id"], row["extraction_method"]
        source_type = row["source_type"]
        confidence = row["confidence"]
        require(re.fullmatch(EVIDENCE_ID, ref) and ref not in by_id and row["claim_id"] == claim_id
                and re.fullmatch("source:" + HEX, row["source_ref"])
                and METHODS.get(method) == (source_type, row["producer"], row["confidence_basis"])
                and type(confidence) in (int, float) and 0 <= confidence <= 1,
                "citation_invalid")
        if row["confidence_basis"] == "literal_observation":
            require(confidence == 1, "citation_invalid")
        if source_type in {"pdf", "image"}:
            require(re.fullmatch(HEX, row["attachment_sha256"]), "citation_invalid")
        if source_type == "contract":
            require(policy is not None and row["policy_edition_id"] == policy["edition_id"], "citation_invalid")
        by_id[ref] = row
    return by_id


def registry_field(by_id, policy, field):
    ref = policy["evidence_ids"].get(field)
    row = by_id.get(ref)
    require(row is not None and row["producer"] == "policy_registry"
            and row["attributes"].get("policy_field") == field
            and row["attributes"].get("policy_value") == policy[field], "citation_invalid")
    return ref


def mandatory_clauses(context, by_id):
    contract = context["contract"]
    clauses = {}
    for ref in contract["mandatory_evidence_ids"]:
        row = by_id.get(ref)
        require(row is not None and row["extraction_method"] == "contract_clause", "citation_invalid")
        attrs = row["attributes"]
        topic = attrs["topic"]
        require(attrs["binding"] == "mandatory" and topic in contract["required_topics"] and topic not in clauses,
                "citation_invalid")
        clauses[topic] = (ref, attrs.get("decision_rule"))
    return clauses


def reason(code, *refs):
    return {"code": code, "evidence_ids": list(dict.fromkeys(ref for ref in refs if ref is not None))}


def proposal(outcome, *reasons, amounts=None):
    return {"outcome": outcome, "reasons": list(reasons), "amounts": amounts}


def cents(value):
    require(type(value) is str and re.fullmatch(r"[0-9]{1,9}\.[0-9]{2}", value))
    whole, fraction = value.split(".")
    return int(whole) * 100 + int(fraction)


def iso_date(value):
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value)
    return parsed


def incident_facts(context, by_id):
    incident = context["incident"]
    event, event_id, date_id = (incident[key] for key in ("event", "event_evidence_id", "date_evidence_id"))
    event_row, date_row = by_id.get(event_id), by_id.get(date_id)
    require(event_row is not None and event_row["source_type"] == "form" and date_row is not None
            and date_row["source_type"] == "form", "citation_invalid")
    attrs = event_row["attributes"]
    require(event in {attrs.get("incident_type"), attrs.get("narrative_event")}, "citation_invalid")
    narratives = [row for row in by_id.values() if row["source_type"] == "form" and "narrative_event" in row["attributes"]]
    require(len(narratives) == 1, "citation_invalid")
    return event, event_id, date_id, iso_date(date_row["attributes"]["incident_date"]), narratives[0]


def supports_repair(narrative, component):
    if component["repair_operation"] in {"alignment", "detailing"} or component["part"] is None:
        return False
    return any(item["part"] == component["part"] and item["incident_relationship"] == "associated"
               and item["side"] == component["side"] and item["position"] == component["position"]
               and item["damage_type"] in (None, component["damage_type"])
               and (item["side"] or item["position"] or item["damage_type"])
               for item in narrative["damage"])


def quote_scope_mismatches(declared, priced):
    def matches(scope, item):
        return (scope["incident_relationship"] != "unresolved"
                and all(scope[key] == item[key] for key in COMPONENT_FIELDS[:3])
                and all(scope[key] in (None, item[key]) for key in COMPONENT_FIELDS[3:]))

    missing = [scope for scope in declared if not any(matches(scope, item) for item in priced)]
    # A separately priced, excluded service such as detailing does not add a vehicle component.
    unlisted = [item for item in priced
                if not (item["part"] is None and item["incident_relationship"] == "unrelated"
                        and item["repair_operation"] in {"alignment", "detailing"})
                and not any(matches(scope, item) for scope in declared)]
    return missing, unlisted


def repair_estimate(context, by_id, incident_day, narrative):
    estimates = []
    for group in context["estimate_evidence_groups"]:
        rows = [by_id[ref] for ref in group]
        require(rows and len({row.get("attachment_sha256") for row in rows}) == 1
                and all(row["source_type"] == "pdf" for row in rows), "citation_invalid")
        proof = context["repair_proofs"].get(rows[0]["attachment_sha256"])
        require(proof is not None, "citation_invalid")
        dates, totals = {}, {}
        row_ids = set(group)
        for row in rows:
            attrs, ref = row["attributes"], row["evidence_id"]
            if "estimate_date" in attrs:
                dates.setdefault(iso_date(attrs["estimate_date"]), ref)
            if "repair_total_eur" in attrs:
                totals.setdefault(cents(attrs["repair_total_eur"]), ref)
        if len(totals) != 1 or len(dates) != 1:
            return None
        day, date_ref = next(iter(dates.items()))
        if day < incident_day:
            return None
        value, total_ref = next(iter(totals.items()))
        components = proof["components"]
        require(components and all(item["evidence_id"] in row_ids for item in components), "citation_invalid")
        matched = [item for item in components if item["incident_relationship"] == "matched"]
        require(matched and all(supports_repair(narrative, item) for item in matched)
                and set(proof["eligible_ids"]) == {item["evidence_id"] for item in matched}, "citation_invalid")
        if proof["itemized"]:
            refs = [item["evidence_id"] for item in components]
            actual = {row["evidence_id"]: row["attributes"]["item_cents"] for row in rows if "item_cents" in row["attributes"]}
            declared = [scope for row in rows for scope in row["attributes"].get("declared_components", ())]
            require(len(refs) == len(actual) and set(refs) == actual.keys()
                    and all(item["amount_cents"] == actual[item["evidence_id"]]
                            and item["incident_relationship"] in {"matched", "unrelated"} for item in components)
                    and sum(actual.values()) == value, "citation_invalid")
            for item in components:
                source_item = by_id[item["evidence_id"]]["attributes"].get("priced_component")
                require(source_item is not None
                        and all(item[key] == source_item[key] for key in COMPONENT_FIELDS)
                        and (item["incident_relationship"] != "matched"
                             or source_item["incident_relationship"] == "unresolved_until_compared"),
                        "citation_invalid")
            missing, unlisted = quote_scope_mismatches(declared, components)
            if not declared or missing or unlisted:
                return None
            eligible = sum(item["amount_cents"] for item in matched)
        else:
            require(len(matched) == len(components) and all(by_id[item["evidence_id"]]["attributes"].get("has_repair_scope") is True
                                                          for item in components), "citation_invalid")
            eligible = value
        scope_refs = list(dict.fromkeys([*(item["evidence_id"] for item in components),
                                        *(row["evidence_id"] for row in rows
                                          if row["attributes"].get("has_repair_scope") is True)]))
        estimates.append((value, eligible, total_ref, date_ref, scope_refs))
    if not estimates or len({(value, eligible) for value, eligible, *_ in estimates}) != 1:
        return None
    return estimates[0]


def review_findings(context, by_id, clauses):
    fraud, audit = context["fraud"], context["consistency"]
    score, level = fraud["decision_risk_score"], fraud["risk_level"]
    require(fraud["confirmed_fraud"] is False and fraud["score"] == score and level in {"unknown", "low", "elevated", "high"}
            and (score is None) == (level == "unknown") and (score is None or (type(score) in (int, float) and 0 <= score <= 1)))
    require(type(fraud["review_threshold"]) in (int, float) and 0 < fraud["review_threshold"] <= 1)
    findings = audit["findings"]
    signals = fraud["signal_details"]
    for item in (*findings, *signals):
        require(all(ref in by_id for ref in item["evidence_ids"]), "citation_invalid")
    evidence_clause, evidence_rule = clauses.get("evidence_requirement", (None, None))
    if evidence_rule != "incident_and_damage_evidence_required":
        evidence_clause = None
    review_clause, review_rule = clauses.get("fraud_review", (None, None))
    if review_rule != "material_contradictions_require_review":
        review_clause = None
    reasons = []
    if score is not None and score >= fraud["review_threshold"]:
        require(bool(signals), "citation_invalid")
        reasons.append(reason("elevated_fraud_indicators", review_clause or evidence_clause,
                              *(ref for item in signals for ref in item["evidence_ids"])))
    contradictions = [item for item in findings if item["kind"] == "contradiction" and item["material"]]
    if contradictions:
        reasons.append(reason("contradictory_evidence", review_clause or evidence_clause,
                              *(ref for item in contradictions for ref in item["evidence_ids"])))
    incomplete = [item for item in findings if item["kind"] in {"missing", "uncertain"} and item["material"]
                  and item["code"] != "contract_unresolved"]
    if incomplete:
        reasons.append(reason("incomplete_evidence", evidence_clause,
                              *(ref for item in incomplete for ref in item["evidence_ids"])))
    if score is None or fraud["assessment_status"] != "assessed":
        reasons.append(reason("fraud_assessment_incomplete", evidence_clause, context["incident"]["event_evidence_id"]))
    return reasons


def decide(context):
    by_id = evidence_index(context)
    contract = context["contract"]
    clauses = mandatory_clauses(context, by_id)
    reviews = review_findings(context, by_id, clauses)
    policy = contract["policy"]
    if contract["applicability_status"] != "bound" or policy is None:
        refs = []
        if policy and "missing_effective_dates" in contract["policy_condition_issues"]:
            refs.append(clauses.get("collision_coverage", (None, None))[0])
            refs.extend(registry_field(by_id, policy, key) for key in ("effective_from", "effective_to") if policy[key])
        if policy and "unsupported_coverage_code" in contract["policy_condition_issues"]:
            refs.append(registry_field(by_id, policy, "coverage"))
        return proposal("human_review", reason("contract_applicability_unresolved", *refs), *reviews)
    require(contract["status"] == "retrieved" and contract["event_resolved"]
            and set(clauses) == set(contract["required_topics"]) and not contract["missing_topics"]
            and not contract["policy_condition_issues"] and policy["unmapped_coverage_count"] == 0)
    event, event_id, incident_id, day, narrative = incident_facts(context, by_id)
    interpretation = narrative["attributes"]["narrative_interpretation"]
    date_supported = interpretation["asserted_date"] in (None, day.isoformat())
    valid_from = registry_field(by_id, policy, "effective_from")
    valid_to = registry_field(by_id, policy, "effective_to")
    coverage = registry_field(by_id, policy, "coverage")
    start, end = iso_date(policy["effective_from"]), iso_date(policy["effective_to"])
    require(start <= end)
    dates = (incident_id, valid_from, valid_to)
    coverage_clause, coverage_rule = clauses.get("collision_coverage", (None, None))
    evidence_clause, evidence_rule = clauses.get("evidence_requirement", (None, None))
    contradiction = any(item["kind"] == "contradiction" and item["material"]
                        for item in context["consistency"]["findings"])
    disputed_dates = any(item["code"] == "conflicting_estimate_values"
                         and item["details"].get("field") == "estimate_date"
                         for item in context["consistency"]["findings"])
    if event == "mechanical_failure":
        if contradiction:
            return proposal("human_review", *reviews)
        exclusion, rule = clauses.get("mechanical_exclusion", (None, None))
        if rule != "mechanical_without_collision_exclusion":
            return proposal("human_review", reason("unsupported_policy_rule", exclusion, event_id), *reviews)
        narrative_id = narrative["evidence_id"]
        if (interpretation["assertion"] != "mechanical" or not date_supported
                or interpretation["mechanical"] != "affirmed" or interpretation["collision"] != "denied"
                or interpretation["unresolved_clauses"] or interpretation["language"] != "en_fr"
                or interpretation["damage_relation"] in {"denied", "pre_existing"}):
            return proposal("human_review", reason("exclusion_conditions_unverified", exclusion, event_id, narrative_id),
                            *reviews)
        if not start <= day <= end:
            return proposal("human_review", reason("exclusion_conditions_unverified", exclusion, event_id, *dates), *reviews)
        return proposal("not_covered", reason("mechanical_exclusion", exclusion, event_id, narrative_id, coverage, *dates))
    if event != "collision" or coverage_rule != "collision_within_policy_period":
        return proposal("human_review", reason("unsupported_policy_rule", coverage_clause, event_id), *reviews)
    supporting_policy = reason("collision_policy_in_force", coverage_clause, event_id, coverage, *dates)
    if (interpretation["assertion"] not in {"direct", "event_summary"} or not date_supported
            or interpretation["collision"] != "affirmed" or interpretation["unresolved_clauses"]
            or interpretation["language"] != "en_fr" or interpretation["damage_relation"] in {"denied", "pre_existing"}):
        if start <= day <= end and "collision_damage" in policy["coverage"]:
            reviews.append(supporting_policy)
        return proposal("human_review", reason("event_support_unverified", narrative["evidence_id"]), *reviews)
    if (contradiction and "collision_damage" not in policy["coverage"]) or (
        (contradiction or disputed_dates) and not start <= day <= end
    ):
        return proposal("human_review", *reviews)
    if not start <= day <= end:
        return proposal("not_covered", reason("outside_policy_period", coverage_clause, event_id, *dates))
    if "collision_damage" not in policy["coverage"]:
        return proposal("not_covered", reason("collision_coverage_absent", coverage_clause, event_id, coverage, *dates))
    if reviews:
        return proposal("human_review", *reviews, supporting_policy)
    deductible_clause, deductible_rule = clauses.get("deductible", (None, None))
    if evidence_rule != "incident_and_damage_evidence_required" or deductible_rule != "deductible_from_eligible_repair":
        return proposal("human_review", reason("unsupported_policy_rule", evidence_clause, deductible_clause))
    estimate = (repair_estimate(context, by_id, day, interpretation)
                if interpretation["damage_relation"] == "associated" else None)
    declared = [(ref, cents(row["attributes"]["declared_amount_eur"])) for ref, row in by_id.items()
                if row["source_type"] == "form" and "declared_amount_eur" in row["attributes"]]
    if estimate is None or len(declared) != 1 or declared[0][1] != estimate[0]:
        return proposal("human_review", reason("repair_amount_unverified", evidence_clause, event_id))
    total, eligible, total_ref, estimate_date, scope_refs = estimate
    deductible = cents(policy["deductible_eur"])
    deductible_ref = registry_field(by_id, policy, "deductible_eur")
    return proposal("covered", reason("collision_covered", coverage_clause, evidence_clause, event_id,
                                      narrative["evidence_id"], coverage,
                                      *dates, *scope_refs, estimate_date),
                    reason("estimate_less_deductible", deductible_clause, deductible_ref, total_ref, declared[0][0],
                           *scope_refs),
                    amounts={"currency": "EUR", "documented_repair_cents": total, "eligible_repair_cents": eligible,
                             "deductible_cents": deductible, "estimated_net_after_deductible_cents": max(0, eligible - deductible)})


def deny_external_io(event, _):
    if event == "open" or event.startswith(("os.", "socket.", "subprocess.", "ctypes.", "urllib.")):
        raise PermissionError("The decision worker can only use its existing input and output streams.")


def main():
    sys.addaudithook(deny_external_io)
    try:
        context = load_context(sys.stdin.buffer.read(MAX_CONTEXT_BYTES + 1))
        result = decide(context)
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
        require(len(encoded) <= MAX_PROPOSAL_BYTES)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return 2
    sys.stdout.buffer.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
