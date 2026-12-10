import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader

from ..intake import parse_money
from ..models import Issue
from . import Observation, SpecialistOutput


MAX_PDF_PAGES = 20
MAX_PAGE_CHARACTERS = 100_000
MAX_PAGE_STREAM_BYTES = 8 * 1024 * 1024
MAX_OCR_PAGES = 5
MAX_DOCUMENT_OBSERVATIONS = 100
FIELD_NAMES = {
    "reference": "estimate_reference",
    "estimate reference": "estimate_reference",
    "quote reference": "estimate_reference",
    "vehicule": "vehicle_description",
    "vehicle": "vehicle_description",
    "zone": "repair_scope",
    "repair area": "repair_scope",
    "damage area": "repair_scope",
    "repair item": "repair_item",
    "poste de reparation": "repair_item",
    "montant total ttc": "repair_total_eur",
    "total ttc": "repair_total_eur",
    "total": "repair_total_eur",
    "grand total": "repair_total_eur",
    "total incl vat": "repair_total_eur",
    "date du devis": "estimate_date",
    "estimate date": "estimate_date",
    "quote date": "estimate_date",
}


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float


OcrPage = Callable[[bytes, int], list[OcrLine]]


@dataclass(frozen=True)
class DocumentLine:
    locator: str
    method: str
    text: str
    confidence: float


@dataclass(frozen=True)
class DocumentRead:
    lines: tuple[DocumentLine, ...]
    issues: tuple[Issue, ...]


def normalized_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in normalized if not unicodedata.combining(char)).split())


def parse_eur(value: str) -> str:
    value = value.replace("\u00a0", " ").replace("\u202f", " ").strip()
    match = re.fullmatch(r"(?:EUR|€)\s*([0-9., ]+)|([0-9., ]+)\s*(?:EUR|€)", value, re.IGNORECASE)
    if not match:
        raise ValueError("Expected an explicit euro currency.")
    amount = (match.group(1) or match.group(2)).strip()
    if re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:[.,][0-9]{1,2})?", amount):
        amount = amount.replace(" ", "").replace(",", ".")
    elif re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}", amount):
        amount = amount.replace(",", "")
    elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}", amount):
        amount = amount.replace(".", "").replace(",", ".")
    else:
        raise ValueError("The number format is ambiguous.")
    return str(parse_money(Decimal(amount), "repair_total_eur"))


def line_field(text: str) -> tuple[str | None, str, str]:
    label, separator, value = text.partition(":")
    label = normalized_label(label) if separator and len(label) <= 80 else ""
    return FIELD_NAMES.get(label), label, value.strip()


def observation_from_line(line: DocumentLine) -> Observation:
    field, label, value = line_field(line.text)
    if field is None or not value or len(value) > 256:
        raise ValueError("Expected a supported labeled field value.")
    if field == "repair_total_eur":
        value = parse_eur(value)
    if field == "repair_item":
        description, delimiter, amount = value.rpartition("|")
        if not delimiter or not description.strip() or "|" in description:
            raise ValueError("Expected one repair operation and an explicit EUR line total.")
        value = f"{description.strip()} | {parse_eur(amount)}"
    if field == "estimate_date":
        if label == "date du devis" and re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", value):
            value = datetime.strptime(value, "%d/%m/%Y").date().isoformat()
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            value = date.fromisoformat(value).isoformat()
        else:
            raise ValueError("The date format is ambiguous.")
    return Observation(line.locator, line.method, {field: value}, line.confidence)


def retain_lines(lines, method: str, page: int | None, source: list, issues: list) -> None:
    for number, (text, confidence) in enumerate(lines, start=1):
        field, _, _ = line_field(text)
        if page is None:
            locator = f"line={number}"
        else:
            line_kind = "ocr_line" if method == "pdf_ocr" else "line"
            locator = f"page={page}&{line_kind}={number}"
        if field is None:
            if re.search(r"\d[\d., ]*\s*(?:EUR\b|€)|(?:\bEUR|€)\s*[\d]", text, re.IGNORECASE):
                issues.append(Issue("unparsed_repair_amount", locator,
                                    "An explicit monetary line could not be reconciled to a repair field."))
            continue
        if len(source) >= MAX_DOCUMENT_OBSERVATIONS:
            issues.append(Issue("extraction_failed", locator, "Document observation limit was reached."))
            return
        if len(text) > 400:
            issues.append(Issue("unparsed_document_field", locator, "Labeled line exceeds the supported length."))
            continue
        source.append(DocumentLine(locator, method, text, confidence))


def primary_fields(lines: list[DocumentLine]) -> set[str]:
    fields = set()
    for line in lines:
        try:
            fields.update(observation_from_line(line).attributes)
        except ValueError:
            continue
    return fields


def valid_ocr_lines(lines: object) -> bool:
    return isinstance(lines, list) and len(lines) <= MAX_PAGE_CHARACTERS and all(
        isinstance(line, OcrLine) and type(line.text) is str
        and type(line.confidence) in (int, float) and 0 <= line.confidence <= 1
        for line in lines
    ) and sum(len(line.text) for line in lines) <= MAX_PAGE_CHARACTERS


def pdf_pages(content: bytes, ocr: OcrPage | None, source: list, issues: list) -> None:
    reader = PdfReader(BytesIO(content), strict=True)
    if reader.is_encrypted:
        issues.append(Issue("extraction_failed", "pdf", "Encrypted PDFs require review."))
        return
    count = len(reader.pages)
    if not 1 <= count <= MAX_PDF_PAGES:
        issues.append(Issue("low_quality", "pdf", "PDF page count is outside the supported range."))
        return

    ocr_pages = 0
    for page_number, page in enumerate(reader.pages, start=1):
        if len(source) >= MAX_DOCUMENT_OBSERVATIONS:
            issues.append(Issue("extraction_failed", f"page={page_number}", "Document observation limit was reached."))
            break
        page_ref = f"page={page_number}"
        try:
            stream = page.get_contents()
            if stream is not None and len(stream.get_data()) > MAX_PAGE_STREAM_BYTES:
                issues.append(Issue("low_quality", page_ref, "PDF page content stream exceeds the limit."))
                continue
            text = page.extract_text() or ""
        except Exception:
            issues.append(Issue("extraction_failed", page_ref, "PDF page text could not be read."))
            continue
        if len(text) > MAX_PAGE_CHARACTERS:
            issues.append(Issue("low_quality", page_ref, "PDF page text exceeds the limit."))
            continue
        before_native = len(source)
        retain_lines(((line, 1.0) for line in text.splitlines()), "pdf_text", page_number, source, issues)
        native = source[before_native:]
        needs_ocr = not text.strip()
        if not needs_ocr and not {"repair_total_eur", "estimate_date"} <= primary_fields(native):
            try:
                needs_ocr = bool(page.images)
            except Exception:
                issues.append(Issue("extraction_failed", page_ref, "PDF image inventory could not be read."))
                continue
        if not needs_ocr or len(source) >= MAX_DOCUMENT_OBSERVATIONS:
            continue
        if ocr is None:
            issues.append(Issue("ocr_unavailable", page_ref, "Page may need OCR and no adapter is available."))
            continue
        if ocr_pages >= MAX_OCR_PAGES:
            issues.append(Issue("low_quality", page_ref, "OCR page limit was reached."))
            continue
        ocr_pages += 1
        try:
            lines = ocr(content, page_number - 1)
        except Exception:
            issues.append(Issue("extraction_failed", page_ref, "OCR failed for this page."))
            continue
        if not valid_ocr_lines(lines):
            issues.append(Issue("invalid_specialist_output", page_ref, "OCR returned malformed or oversized lines."))
            continue
        if not lines:
            issues.append(Issue("low_quality", page_ref, "OCR returned no readable text."))
            continue
        retain_lines(((line.text, line.confidence) for line in lines), "pdf_ocr", page_number, source, issues)


def read_document(content: bytes, media_type: str, ocr: OcrPage | None = None) -> DocumentRead:
    source: list[DocumentLine] = []
    issues: list[Issue] = []
    if media_type == "text/plain":
        if len(content) > MAX_PAGE_CHARACTERS * 4 + 3:
            return DocumentRead((), (Issue("low_quality", "txt", "Text exceeds the size limit."),))
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return DocumentRead((), (Issue("low_quality", "txt", "Text is not valid UTF-8."),))
        if len(text) > MAX_PAGE_CHARACTERS or any(ord(char) < 32 and char not in "\r\n\t" for char in text):
            return DocumentRead((), (Issue("low_quality", "txt", "Text is too long or contains binary data."),))
        retain_lines(((line, 1.0) for line in text.splitlines()), "txt_field", None, source, issues)
    elif media_type == "application/pdf":
        try:
            pdf_pages(content, ocr, source, issues)
        except Exception:
            issues.append(Issue("extraction_failed", "pdf", "PDF could not be parsed."))
    else:
        issues.append(Issue("unsupported_format", "document", "Document format is unsupported."))
    return DocumentRead(tuple(source), tuple(issues))


def extract_read_document(reading: DocumentRead) -> SpecialistOutput:
    observations = []
    issues = list(reading.issues)
    for line in reading.lines:
        try:
            observations.append(observation_from_line(line))
        except ValueError:
            field, _, _ = line_field(line.text)
            issues.append(Issue("unparsed_document_field", line.locator, f"Could not parse {field}."))
    if not observations and not issues:
        issues.append(Issue("low_quality", "document", "No supported estimate fields were found."))
    return SpecialistOutput(tuple(observations), tuple(issues))


def extract_document(content: bytes, media_type: str, ocr: OcrPage | None = None) -> SpecialistOutput:
    return extract_read_document(read_document(content, media_type, ocr))
