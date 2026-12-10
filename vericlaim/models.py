from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    message: str


@dataclass(frozen=True)
class Incident:
    date: date
    description: str
    incident_type: str | None
    location: str | None
    estimated_amount_eur: Decimal | None
    estimated_amount_ref: str | None


@dataclass(frozen=True)
class Policy:
    policy_id: str
    source: str
    source_ref: str
    coverage: tuple[str, ...]
    deductible_eur: Decimal
    product: str | None
    effective_from: date | None
    effective_to: date | None
    policy_version: str | None = None


@dataclass(frozen=True)
class Attachment:
    role: str
    media_type: str
    source_ref: str
    sha256: str


@dataclass(frozen=True)
class Claim:
    claim_id: str
    domain: str
    form_ref: str
    incident: Incident
    policy_id: str
    policy: Policy | None
    declared_policy: Policy | None
    policy_authority: str
    attachments: tuple[Attachment, ...]
    declared_at: datetime | None
    reported_by: str | None


@dataclass(frozen=True)
class IntakeResult:
    claim: Claim | None
    issues: tuple[Issue, ...] = ()
    claim_id: str | None = None
    form_ref: str | None = None
    official_fixture: bool = False
