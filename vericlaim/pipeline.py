from dataclasses import dataclass
from pathlib import Path

from .intake import load_claims
from .models import Claim, IntakeResult, Issue


@dataclass(frozen=True)
class SpecialistStep:
    specialist: str
    status: str
    source_refs: tuple[str, ...]


@dataclass(frozen=True)
class IntakePlan:
    state: str
    claim: Claim | None
    issues: tuple[Issue, ...]
    steps: tuple[SpecialistStep, ...]
    claim_id: str | None
    form_ref: str | None


def plan_claim(result: IntakeResult) -> IntakePlan:
    claim = result.claim
    if claim is None:
        return IntakePlan("invalid_input", None, result.issues, (), result.claim_id, result.form_ref)

    steps = [SpecialistStep("form", "planned", (claim.form_ref,))]
    for role in ("document", "image"):
        source_refs = tuple(
            attachment.source_ref for attachment in claim.attachments if attachment.role == role
        )
        status = "planned" if source_refs else "unavailable"
        steps.append(SpecialistStep(role, status, source_refs))
    state = "degraded" if result.issues else "ready"
    return IntakePlan(state, claim, result.issues, tuple(steps), claim.claim_id, claim.form_ref)


def prepare_claims(
    manifest: Path, *, dossier_root: Path | None = None, policy_registry: Path | None = None,
    official_fixtures: bool = False,
) -> tuple[IntakePlan, ...]:
    results = load_claims(
        manifest, dossier_root=dossier_root, policy_registry=policy_registry, official_fixtures=official_fixtures
    )
    return tuple(plan_claim(result) for result in results)
