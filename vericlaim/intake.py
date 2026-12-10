import json
import os
from datetime import date, datetime
from decimal import Context, Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

from .attachments import check_attachment
from .files import UnsafeFileError, open_regular_file
from .models import Attachment, Claim, Incident, IntakeResult, Issue, Policy


MAX_JSON_BYTES = 1024 * 1024
MAX_ATTACHMENTS = 20
MAX_CLAIMS = 100
MAX_EUR = Decimal("999999999.99")
FIXTURE_ROOT = Path(__file__).resolve().parent.parent / "data"
FIXTURE_ASSETS = FIXTURE_ROOT / "sample-claim"
DEMO_MANIFEST = FIXTURE_ASSETS / "claim.json"
PACK_MANIFEST = FIXTURE_ROOT / "synthetic-dataset" / "claims.json"
PACK_POLICIES = PACK_MANIFEST.with_name("policies.json")
COVERAGE_ALIASES = {"dommages collision": "collision_damage"}


class InputError(ValueError):
    def __init__(self, code: str, field: str, message: str):
        self.issue = Issue(code, field, message)
        super().__init__(message)


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON object key.")
        result[name] = value
    return result


def reject_constant(_value: str) -> None:
    raise ValueError("Non-finite JSON number.")


def read_json(path: Path, root: Path, field: str) -> tuple[object, str]:
    path = Path(os.path.abspath(path))
    if not path.is_relative_to(root):
        raise InputError("unsafe_input_path", field, "File resolves outside the dossier root.")
    try:
        with open_regular_file(root, path) as (file, _):
            if path.suffix.lower() != ".json":
                raise InputError("unsupported_format", field, "Expected a .json file.")
            raw = file.read(MAX_JSON_BYTES + 1)
    except UnsafeFileError as error:
        raise InputError("unsafe_input_path", field, str(error)) from error
    except FileNotFoundError as error:
        raise InputError("missing_file", field, "JSON file was not found.") from error
    except OSError as error:
        raise InputError("invalid_input", field, "JSON file could not be read.") from error
    if len(raw) > MAX_JSON_BYTES:
        raise InputError("invalid_input", field, "JSON file exceeds the byte limit.")
    try:
        content = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique_object,
            parse_float=Decimal,
            parse_constant=reject_constant,
        )
    except (ValueError, InvalidOperation, RecursionError) as error:
        raise InputError("invalid_input", field, "Expected valid, unambiguous UTF-8 JSON.") from error
    return content, path.relative_to(root).as_posix()


def required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("invalid_input", field, "Expected a non-empty string.")
    return value


def optional_text(value: object, field: str) -> str | None:
    if value is None:
        return None
    return required_text(value, field)


def parse_date(value: object, field: str) -> date:
    text = required_text(value, field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError as error:
        raise InputError("invalid_input", field, "Expected a valid YYYY-MM-DD date.") from error
    if parsed.isoformat() != text:
        raise InputError("invalid_input", field, "Expected a valid YYYY-MM-DD date.")
    return parsed


def parse_declared_at(value: object) -> datetime | None:
    if value is None:
        return None
    text = required_text(value, "declared_at")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise InputError("invalid_input", "declared_at", "Expected an ISO 8601 timestamp.") from error
    if parsed.tzinfo is None:
        raise InputError("invalid_input", "declared_at", "Timestamp must include a time zone.")
    return parsed


def parse_money(value: object, field: str) -> Decimal:
    if type(value) is not int and not isinstance(value, Decimal):
        raise InputError("invalid_input", field, "Expected a numeric EUR amount.")
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0:
        raise InputError("invalid_input", field, "EUR amount must be finite and non-negative.")
    if amount > MAX_EUR:
        raise InputError("invalid_input", field, f"EUR amount cannot exceed {MAX_EUR}.")
    parts = amount.as_tuple()
    digits_beyond_cents = -parts.exponent - 2
    if digits_beyond_cents > 0 and any(parts.digits[-digits_beyond_cents:]):
        raise InputError("invalid_input", field, "EUR amount cannot contain fractional cents.")
    return amount.copy_abs().quantize(Decimal("0.01"), context=Context(prec=12))


def parse_policy(data: dict, source: str, source_ref: str, field: str) -> Policy:
    policy_id = required_text(data.get("policy_id"), f"{field}.policy_id")
    coverage = data.get("coverage")
    if source == "inline" and isinstance(coverage, str):
        coverage = [coverage]
    if not isinstance(coverage, list) or not coverage:
        raise InputError("invalid_input", f"{field}.coverage", "Expected at least one coverage entry.")
    coverage_names = tuple(required_text(item, f"{field}.coverage") for item in coverage)
    effective_from = None
    effective_to = None
    if source == "registry" or "effective_from" in data:
        effective_from = parse_date(data.get("effective_from"), f"{field}.effective_from")
    if source == "registry" or "effective_to" in data:
        effective_to = parse_date(data.get("effective_to"), f"{field}.effective_to")
    if effective_from is not None and effective_to is not None and effective_from > effective_to:
        raise InputError("invalid_input", field, "Policy effective dates are reversed.")
    return Policy(
        policy_id=policy_id,
        source=source,
        source_ref=source_ref,
        coverage=coverage_names,
        deductible_eur=parse_money(data.get("deductible_eur"), f"{field}.deductible_eur"),
        product=optional_text(data.get("product"), f"{field}.product"),
        effective_from=effective_from,
        effective_to=effective_to,
        policy_version=optional_text(data.get("policy_version"), f"{field}.policy_version"),
    )


def read_policies(path: Path, root: Path) -> dict[str, Policy]:
    entries, source_ref = read_json(path, root, "policies")
    if not isinstance(entries, list):
        raise InputError("invalid_input", "policies", "Expected an array of policy records.")
    policies = {}
    for index, entry in enumerate(entries):
        field = f"policies[{index}]"
        if not isinstance(entry, dict):
            raise InputError("invalid_input", field, "Expected a policy object.")
        policy = parse_policy(entry, "registry", f"{quote(source_ref)}#/{index}", field)
        if policy.policy_id in policies:
            raise InputError("duplicate_policy_id", f"{field}.policy_id", "Policy ID is duplicated.")
        policies[policy.policy_id] = policy
    return policies


def select_policy(
    policy_id: str, declared: Policy | None, policies: dict[str, Policy] | None,
    fixture: bool, issues: list[Issue],
) -> tuple[Policy | None, str]:
    if policies is None and fixture and declared is not None:
        return declared, "synthetic_fixture"
    verified = policies.get(policy_id) if policies is not None else None
    if verified is None:
        issues.append(Issue("unresolved_policy", "policy_id", "No trusted policy matched this ID."))
        return None, "unresolved"
    if declared is not None:
        declared_labels = (name.strip().casefold() for name in declared.coverage)
        declared_coverage = {COVERAGE_ALIASES.get(name, name) for name in declared_labels}
        verified_coverage = {name.strip().casefold() for name in verified.coverage}
        changed_terms = declared_coverage != verified_coverage or declared.deductible_eur != verified.deductible_eur
        for term in ("effective_from", "effective_to", "product", "policy_version"):
            stated = getattr(declared, term)
            trusted = getattr(verified, term)
            if stated is not None and trusted is not None and stated != trusted:
                changed_terms = True
        if changed_terms:
            issues.append(Issue("policy_conflict", "policy", "Declared terms differ from the policy registry."))
            return verified, "conflict"
    return verified, "registry"


def parse_incident(data: dict, form_ref: str) -> Incident:
    incident = data.get("incident")
    if not isinstance(incident, dict):
        raise InputError("invalid_input", "incident", "Expected an incident object.")
    amount = None
    amount_ref = None
    for container, pointer, field in (
        (incident, "/incident/estimated_amount_eur", "incident.estimated_amount_eur"),
        (data, "/estimated_amount_eur", "estimated_amount_eur"),
    ):
        value = container.get("estimated_amount_eur")
        if value is None:
            continue
        parsed_amount = parse_money(value, field)
        if amount is not None and amount != parsed_amount:
            raise InputError("invalid_input", field, "The form contains conflicting estimate amounts.")
        if amount is None:
            amount = parsed_amount
            amount_ref = form_ref + pointer
    return Incident(
        date=parse_date(incident.get("date"), "incident.date"),
        description=required_text(incident.get("description"), "incident.description"),
        incident_type=optional_text(incident.get("type"), "incident.type"),
        location=optional_text(incident.get("location"), "incident.location"),
        estimated_amount_eur=amount,
        estimated_amount_ref=amount_ref,
    )


def collect_attachments(
    entries: object, attachment_dir: Path, allowed_dir: Path, root: Path, issues: list[Issue]
) -> tuple[Attachment, ...]:
    if not isinstance(entries, list):
        raise InputError("invalid_input", "attachments", "Expected an array of attachments.")
    if not entries:
        issues.append(Issue("missing_attachments", "attachments", "No attachments were supplied."))
    if len(entries) > MAX_ATTACHMENTS:
        raise InputError("invalid_input", "attachments", f"At most {MAX_ATTACHMENTS} attachments are allowed.")
    attachments = []
    seen = set()
    for index, entry in enumerate(entries):
        field = f"attachments[{index}]"
        checked = check_attachment(entry, field, attachment_dir, allowed_dir, root, seen)
        if isinstance(checked, Issue):
            issues.append(checked)
        else:
            attachments.append(checked)
    return tuple(attachments)


def normalize_claim(
    data: object,
    form_ref: str,
    attachment_dir: Path,
    root: Path,
    policies: dict[str, Policy] | None,
    fixture_assets: Path | None,
) -> IntakeResult:
    issues: list[Issue] = []
    claim_id = None
    try:
        if not isinstance(data, dict):
            raise InputError("invalid_input", "claim", "Expected a claim object.")
        claim_id = required_text(data.get("claim_id"), "claim_id")
        if data.get("domain", "auto") != "auto":
            raise InputError("invalid_input", "domain", "Only the auto domain is supported.")
        incident = parse_incident(data, form_ref)
        inline = None
        if "policy" in data:
            if not isinstance(data["policy"], dict):
                raise InputError("invalid_input", "policy", "Expected a policy object.")
            inline = parse_policy(data["policy"], "inline", form_ref + "/policy", "policy")
        inline_policy_id = inline.policy_id if inline is not None else None
        policy_id = required_text(data.get("policy_id", inline_policy_id), "policy_id")
        if inline is not None and inline.policy_id != policy_id:
            raise InputError("invalid_input", "policy_id", "The form contains conflicting policy IDs.")
        declared_at = parse_declared_at(data.get("declared_at"))
        reported_by = optional_text(data.get("reported_by"), "reported_by")
        attachments = collect_attachments(
            data.get("attachments", []), attachment_dir, fixture_assets or attachment_dir, root, issues
        )
        if any(issue.code == "unsafe_attachment_path" for issue in issues):
            return IntakeResult(None, tuple(issues), claim_id, form_ref)
        policy, authority = select_policy(policy_id, inline, policies, fixture_assets is not None, issues)
        claim = Claim(
            claim_id=claim_id,
            domain="auto",
            form_ref=form_ref,
            incident=incident,
            policy_id=policy_id,
            policy=policy,
            declared_policy=inline,
            policy_authority=authority,
            attachments=attachments,
            declared_at=declared_at,
            reported_by=reported_by,
        )
    except InputError as error:
        return IntakeResult(None, (*issues, error.issue), claim_id, form_ref)
    return IntakeResult(claim, tuple(issues), claim_id, form_ref, fixture_assets is not None)


def dossier_root_for_manifest(manifest: Path, dossier_root: Path | None, official_fixtures: bool) -> Path:
    if dossier_root is not None:
        return dossier_root
    manifest = Path(os.path.abspath(manifest))
    if official_fixtures and manifest == PACK_MANIFEST:
        return FIXTURE_ROOT
    return manifest.parent


def load_claims(
    manifest: Path, *, dossier_root: Path | None = None, policy_registry: Path | None = None,
    official_fixtures: bool = False,
) -> tuple[IntakeResult, ...]:
    form_ref = None
    try:
        manifest = Path(os.path.abspath(manifest))
        fixture_assets = None
        if official_fixtures:
            if manifest not in {DEMO_MANIFEST, PACK_MANIFEST}:
                raise InputError("invalid_fixture_input", "manifest", "Use a repository-provided fixture manifest.")
            fixture_assets = FIXTURE_ASSETS
            fixture_root = FIXTURE_ROOT if manifest == PACK_MANIFEST else FIXTURE_ASSETS
            if dossier_root is not None and dossier_root.resolve() != fixture_root:
                raise InputError("invalid_fixture_input", "root", "Fixture mode uses the repository data directory.")
            dossier_root = fixture_root
            if policy_registry is not None and Path(os.path.abspath(policy_registry)) != PACK_POLICIES:
                raise InputError("invalid_fixture_input", "policies", "Use the repository policy registry in fixture mode.")
            if manifest == PACK_MANIFEST:
                policy_registry = PACK_POLICIES
        root = dossier_root_for_manifest(manifest, dossier_root, official_fixtures).resolve()
        if dossier_root is not None and not root.is_dir():
            raise InputError("invalid_input", "root", "The dossier root must be a directory.")
        document, source_ref = read_json(manifest, root, "manifest")
        form_ref = quote(source_ref) + "#"
        policies = None
        if policy_registry is not None:
            registry = Path(os.path.abspath(policy_registry))
            if not official_fixtures and registry.parent.resolve().is_relative_to(root):
                raise InputError("unsafe_input_path", "policies", "Keep the trusted registry outside the upload root.")
            policies = read_policies(registry, FIXTURE_ROOT if official_fixtures else registry.parent.resolve())
    except InputError as error:
        return (IntakeResult(None, (error.issue,), form_ref=form_ref),)
    except (OSError, RuntimeError, ValueError):
        issue = Issue("invalid_input", "root", "The dossier root could not be safely resolved.")
        return (IntakeResult(None, (issue,)),)

    manifest_dir = (root / source_ref).parent
    if isinstance(document, dict):
        return (normalize_claim(document, form_ref, manifest_dir, root, policies, fixture_assets),)
    if not isinstance(document, list) or not document:
        issue = Issue("invalid_input", "manifest", "Expected a claim object or non-empty claim array.")
        return (IntakeResult(None, (issue,), form_ref=form_ref),)
    if len(document) > MAX_CLAIMS:
        issue = Issue("invalid_input", "manifest", f"At most {MAX_CLAIMS} claims are allowed per batch.")
        return (IntakeResult(None, (issue,), form_ref=form_ref),)

    seen = set()
    results = []
    for index, entry in enumerate(document):
        attachment_dir = manifest_dir if official_fixtures else manifest_dir / "attachments" / str(index)
        result = normalize_claim(entry, f"{form_ref}/{index}", attachment_dir, root, policies, fixture_assets)
        if result.claim is not None:
            claim_id = result.claim.claim_id
            if claim_id in seen:
                issue = Issue("duplicate_claim_id", f"claims[{index}].claim_id", "Claim ID is duplicated.")
                result = IntakeResult(None, (*result.issues, issue), claim_id, result.form_ref)
            else:
                seen.add(claim_id)
        results.append(result)
    return tuple(results)
