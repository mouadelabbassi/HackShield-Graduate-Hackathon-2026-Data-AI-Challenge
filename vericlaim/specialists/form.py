from ..models import Claim
from . import Observation, SpecialistOutput


def form_fields(claim: Claim) -> dict[str, dict[str, object]]:
    ref = claim.form_ref
    incident = claim.incident
    policy = claim.declared_policy
    policy_ref = policy.source_ref + "/policy_id" if policy else ref + "/policy_id"
    fields = {
        ref + "/incident/date": {"incident_date": incident.date.isoformat()},
        ref + "/incident/description": {"incident_description": incident.description},
        policy_ref: {"declared_policy_id": claim.policy_id},
    }
    for pointer, name, value in (
        ("/incident/type", "incident_type", incident.incident_type),
        ("/incident/location", "incident_location", incident.location),
        ("/declared_at", "declared_at", claim.declared_at.isoformat() if claim.declared_at else None),
        ("/reported_by", "reported_by", claim.reported_by),
    ):
        if value is not None:
            fields[ref + pointer] = {name: value}
    if incident.estimated_amount_ref is not None:
        fields[incident.estimated_amount_ref] = {"declared_amount_eur": str(incident.estimated_amount_eur)}
    if policy is not None:
        fields[policy.source_ref + "/coverage"] = {"declared_coverage": list(policy.coverage)}
        fields[policy.source_ref + "/deductible_eur"] = {"declared_deductible_eur": str(policy.deductible_eur)}
    return fields


def extract_form(fields: dict[str, dict[str, object]]) -> SpecialistOutput:
    observations = tuple(
        Observation(locator, "form_field", attributes.copy(), 1.0)
        for locator, attributes in fields.items()
    )
    return SpecialistOutput(observations)
