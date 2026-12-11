import codecs
import hashlib
import os
from pathlib import Path, PureWindowsPath

from .files import UnsafeFileError, open_regular_file
from .models import Attachment, Claim, Issue


MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
HEADER_BYTES = 8192
FORMATS = {
    ".txt": ("document", "text/plain"),
    ".pdf": ("document", "application/pdf"),
    ".svg": ("image", "image/svg+xml"),
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".wav": ("audio", "audio/wav"),
}
DECLARED_ROLES = {"pdf": "document", "image": "image", "audio": "audio"}
WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
WINDOWS_DEVICES.update(f"{prefix}{number}" for prefix in ("COM", "LPT") for number in "123456789¹²³")


def resolve_attachment(reference: str, attachment_dir: Path, allowed_dir: Path) -> Path:
    path = PureWindowsPath(reference)
    if path.anchor or not path.parts or any(ord(character) < 32 for character in reference):
        raise ValueError("Attachment paths must be relative file paths.")
    for part in path.parts:
        if part == "..":
            continue
        device_name = part.split(".", maxsplit=1)[0].rstrip().upper()
        if part.endswith((".", " ")) or device_name in WINDOWS_DEVICES:
            raise ValueError("Attachment paths must use ordinary file names.")
        if any(character in part for character in '<>:"|?*'):
            raise ValueError("Attachment paths contain a prohibited character.")

    candidate = Path(os.path.abspath(attachment_dir / Path(*path.parts)))
    if not candidate.is_relative_to(allowed_dir):
        raise ValueError("Attachment path is outside the claim's attachment directory.")
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError("The attachment path could not be safely resolved.") from error
    if not resolved.is_relative_to(allowed_dir):
        raise ValueError("The attachment path resolves outside the claim's attachment directory.")
    if resolved != candidate:
        raise ValueError("Attachment paths cannot use filesystem links.")
    return candidate


def has_expected_header(media_type: str, header: bytes, complete: bool) -> bool:
    if not header:
        return False
    if media_type == "application/pdf":
        return header.startswith(b"%PDF-")
    if media_type == "image/png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/jpeg":
        return header.startswith(b"\xff\xd8\xff")
    if media_type == "audio/wav":
        return header.startswith(b"RIFF") and header[8:12] == b"WAVE"
    if media_type == "image/svg+xml":
        prefix = header.removeprefix(codecs.BOM_UTF8).lstrip()
        if prefix.startswith(b"<?xml"):
            _, _, prefix = prefix.partition(b"?>")
            prefix = prefix.lstrip()
        while prefix.startswith(b"<!--"):
            _, _, prefix = prefix.partition(b"-->")
            prefix = prefix.lstrip()
        return prefix.startswith(b"<svg") and prefix[4:5] in (
            b" ", b"\t", b"\r", b"\n", b">", b"/"
        )
    try:
        decoder = codecs.getincrementaldecoder("utf-8-sig")()
        text = decoder.decode(header, final=complete)
    except UnicodeDecodeError:
        return False
    return bool(text.strip()) and all(
        ord(character) >= 32 or character in "\t\n\r" for character in text
    )


def check_attachment(
    entry: object, field: str, attachment_dir: Path, allowed_dir: Path,
    dossier_root: Path, seen: set[str],
) -> Attachment | Issue:
    declared_type = None
    if isinstance(entry, str):
        reference = entry
    elif isinstance(entry, dict):
        reference = entry.get("path")
        declared_type = entry.get("type")
    else:
        return Issue("malformed_attachment", field, "Expected an attachment path or object.")

    if not isinstance(reference, str) or not reference.strip():
        return Issue("malformed_attachment", field, "Expected a non-empty attachment path.")
    try:
        resolved = resolve_attachment(reference, attachment_dir, allowed_dir)
    except ValueError as error:
        return Issue("unsafe_attachment_path", field, str(error))

    if isinstance(entry, dict) and (not isinstance(declared_type, str) or not declared_type.strip()):
        return Issue("malformed_attachment", field, "Expected a non-empty attachment type.")
    extension = PureWindowsPath(reference).suffix.lower()
    if extension not in FORMATS:
        return Issue("unsupported_format", field, "Attachment file extension is not supported.")
    role, media_type = FORMATS[extension]
    if declared_type is not None and DECLARED_ROLES.get(declared_type) != role:
        return Issue("unsupported_format", field, "Declared attachment type does not match its format.")
    source_ref = resolved.relative_to(dossier_root).as_posix()
    if os.path.normcase(source_ref) in seen:
        return Issue("duplicate_attachment", field, "Attachment was already listed.")
    try:
        with open_regular_file(dossier_root, resolved) as (file, metadata):
            if metadata.st_size > MAX_ATTACHMENT_BYTES:
                return Issue("attachment_too_large", field, "Attachment exceeds the byte limit.")
            prefix = file.read(HEADER_BYTES + 1)
            if len(prefix) > MAX_ATTACHMENT_BYTES:
                return Issue("attachment_too_large", field, "Attachment exceeds the byte limit.")
            if not has_expected_header(media_type, prefix[:HEADER_BYTES], len(prefix) <= HEADER_BYTES):
                return Issue("format_mismatch", field, "Attachment contents do not match the stated format.")
            digest = hashlib.sha256(prefix)
            total_bytes = len(prefix)
            while chunk := file.read(64 * 1024):
                total_bytes += len(chunk)
                if total_bytes > MAX_ATTACHMENT_BYTES:
                    return Issue("attachment_too_large", field, "Attachment exceeds the byte limit.")
                digest.update(chunk)
    except UnsafeFileError as error:
        return Issue("unsafe_attachment_path", field, str(error))
    except FileNotFoundError:
        return Issue("missing_file", field, "Attachment file was not found.")
    except OSError:
        return Issue("unreadable_attachment", field, "Attachment file could not be read.")

    seen.add(os.path.normcase(source_ref))
    return Attachment(role, media_type, source_ref, digest.hexdigest())


def read_verified_attachment(claim: Claim, source_ref: str, dossier_root: Path) -> bytes:
    attachment = next((item for item in claim.attachments if item.source_ref == source_ref), None)
    if attachment is None:
        raise ValueError("Attachment was not accepted for this claim.")
    root = dossier_root.resolve()
    path = resolve_attachment(attachment.source_ref, root, root)
    with open_regular_file(root, path) as (file, metadata):
        if metadata.st_size > MAX_ATTACHMENT_BYTES:
            raise ValueError("Attachment exceeds the byte limit.")
        content = file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(content) > MAX_ATTACHMENT_BYTES or hashlib.sha256(content).hexdigest() != attachment.sha256:
        raise ValueError("Attachment content differs from the accepted input.")
    return content
