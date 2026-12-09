from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .attachments import read_verified_attachment
from .evidence import EvidenceError
from .intake import load_claims
from .models import Claim, IntakeResult, Issue
from .specialist_evidence import specialist_records
from .specialists import Observation
from .specialists.document import (
    DocumentLine, DocumentRead, OcrPage, extract_read_document, observation_from_line, read_document,
)
from .specialists.form import extract_form, form_fields
from .specialists.image import DamageDetector, ImageRead, InferenceRun, extract_read_image, read_image
from .worker import WorkerError, WorkerLimits, run_worker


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
    official_fixture: bool = False


@dataclass(frozen=True)
class AttachmentInference:
    source_ref: str
    outcome: InferenceRun


@dataclass(frozen=True)
class StageExecution:
    specialist: str
    status: str
    evidence_count: int
    issues: tuple[Issue, ...] = ()
    inferences: tuple[AttachmentInference, ...] = ()


@dataclass(frozen=True)
class ClaimExecution:
    status: str
    evidence_store_draft: dict | None
    stages: tuple[StageExecution, ...] = ()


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
    return IntakePlan(
        state, claim, result.issues, tuple(steps), claim.claim_id, claim.form_ref, result.official_fixture
    )


def prepare_claims(
    manifest: Path, *, dossier_root: Path | None = None, policy_registry: Path | None = None,
    official_fixtures: bool = False,
) -> tuple[IntakePlan, ...]:
    results = load_claims(
        manifest, dossier_root=dossier_root, policy_registry=policy_registry, official_fixtures=official_fixtures
    )
    return tuple(plan_claim(result) for result in results)


def append_records(accepted: list[dict], incoming: list[dict]) -> None:
    existing = {record["evidence_id"] for record in accepted}
    if any(record["evidence_id"] in existing for record in incoming):
        raise EvidenceError("duplicate_evidence_id", "Specialist output duplicates accepted evidence.")
    accepted.extend(incoming)


def read_pdf_in_worker(content: bytes, ocr: OcrPage | None, limits: WorkerLimits) -> DocumentRead:
    data = run_worker(read_document, content, "application/pdf", ocr, limits=limits)
    return DocumentRead(
        tuple(DocumentLine(**line) for line in data["lines"]),
        tuple(Issue(**issue) for issue in data["issues"]),
    )


def read_raster_in_worker(content: bytes, media_type: str, detector: DamageDetector | None, limits: WorkerLimits) -> ImageRead:
    data = run_worker(read_image, content, media_type, False, detector, limits=limits)
    return ImageRead(
        geometry=Observation(**data["geometry"]) if data["geometry"] is not None else None,
        detections=tuple(Observation(**item) for item in data["detections"]),
        issues=tuple(Issue(**issue) for issue in data["issues"]),
        inference=InferenceRun(**data["inference"]) if data["inference"] is not None else None,
    )


def grounded_document(reading: DocumentRead) -> dict[tuple[str, str], Observation]:
    grounded = {}
    for line in reading.lines:
        try:
            observation = observation_from_line(line)
        except ValueError:
            continue
        grounded[(line.method, line.locator)] = observation
    return grounded


def execute_plan(
    plan: IntakePlan, dossier_root: Path, *, ocr: OcrPage | None = None, detector: DamageDetector | None = None,
    worker_limits: WorkerLimits = WorkerLimits(),
) -> ClaimExecution:
    claim = plan.claim
    if claim is None or plan.claim_id != claim.claim_id or plan.form_ref != claim.form_ref:
        return ClaimExecution("not_run", None)

    evidence: list[dict] = []
    stages: list[StageExecution] = []
    attachments = {attachment.source_ref: attachment for attachment in claim.attachments}
    for step in plan.steps:
        producer = step.specialist
        if step.status == "unavailable":
            issue = Issue(f"missing_{producer}", producer, "No accepted attachment was available for this specialist.")
            stages.append(StageExecution(producer, "unavailable", 0, (issue,)))
            continue

        before = len(evidence)
        issues: list[Issue] = []
        inferences: list[AttachmentInference] = []
        if producer == "form":
            try:
                if step.source_refs != (claim.form_ref,):
                    raise EvidenceError("invalid_provenance", "Form stage has an unauthorized source.")
                fields = form_fields(claim)
                output = extract_form(deepcopy(fields))
                append_records(evidence, specialist_records(
                    output, claim_id=claim.claim_id, producer=producer, form_fields=fields
                ))
                issues.extend(output.issues)
            except EvidenceError as error:
                issues.append(Issue(error.code, "form", str(error)))
            except Exception:
                issues.append(Issue("extraction_failed", "form", "Form specialist failed."))
        else:
            for source_ref in step.source_refs:
                attachment = attachments.get(source_ref)
                if attachment is None or attachment.role != producer or producer not in {"document", "image"}:
                    issues.append(Issue("invalid_provenance", producer, "Stage source was not authorized for this role."))
                    continue
                locator = quote(source_ref)
                try:
                    content = read_verified_attachment(claim, source_ref, dossier_root)
                except FileNotFoundError:
                    issues.append(Issue("missing_file", locator, "Attachment disappeared before specialist processing."))
                    continue
                except (OSError, ValueError):
                    issues.append(Issue("attachment_verification_failed", locator, "Attachment could not be verified."))
                    continue
                try:
                    inference = None
                    if producer == "document":
                        if attachment.media_type == "application/pdf":
                            document = read_pdf_in_worker(content, ocr, worker_limits)
                        else:
                            document = read_document(content, attachment.media_type)
                        grounded = grounded_document(document)
                        output = extract_read_document(document)
                    else:
                        if attachment.media_type == "image/svg+xml":
                            image = read_image(content, attachment.media_type, plan.official_fixture)
                        else:
                            image = read_raster_in_worker(content, attachment.media_type, detector, worker_limits)
                        grounded = {(item.method, item.locator): deepcopy(item) for item in image.findings()}
                        inference = image.inference
                        output = extract_read_image(image)
                    append_records(evidence, specialist_records(
                        output, claim_id=claim.claim_id, producer=producer, attachment=attachment,
                        allow_svg_metadata=plan.official_fixture, ocr_enabled=ocr is not None, detector=detector,
                        grounded=grounded,
                    ))
                    issues.extend(Issue(issue.code, locator + "#" + issue.field, issue.message) for issue in output.issues)
                    if inference is not None:
                        inferences.append(AttachmentInference(locator, inference))
                except WorkerError as error:
                    issues.append(Issue(error.code, locator, str(error)))
                    if producer == "image":
                        inferences.append(AttachmentInference(locator, InferenceRun(error.code)))
                except EvidenceError as error:
                    issues.append(Issue(error.code, locator, str(error)))
                    if producer == "image" and attachment.media_type != "image/svg+xml":
                        inferences.append(AttachmentInference(locator, InferenceRun("invalid_output")))
                except Exception:
                    issues.append(Issue("extraction_failed", locator, "Attachment specialist failed."))

        count = len(evidence) - before
        if not count and not issues:
            issues.append(Issue("extraction_failed", producer, "Specialist returned no evidence."))
        status = "completed" if not issues else ("partial" if count else "failed")
        stages.append(StageExecution(producer, status, count, tuple(issues), tuple(inferences)))

    status = "completed" if plan.state == "ready" and all(stage.status == "completed" for stage in stages) else "partial"
    if not evidence:
        status = "failed"
    draft = {"claim_id": claim.claim_id, "domain": claim.domain, "evidences": evidence}
    return ClaimExecution(status, draft, tuple(stages))
