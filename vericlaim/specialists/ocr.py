import csv
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from contextlib import closing
from functools import partial
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryFile
from threading import Thread

from .document import OcrLine, OcrPage


MAX_RENDER_EDGE = 2200
MAX_TSV_BYTES = 1024 * 1024
MAX_RENDER_BYTES = 16 * 1024 * 1024
OCR_TIMEOUT_SECONDS = 12


def tesseract_lines(output: bytes) -> list[OcrLine]:
    if len(output) > MAX_TSV_BYTES:
        raise ValueError("OCR output exceeds the size limit.")
    groups: dict[tuple[str, ...], list[tuple[str, float]]] = {}
    for row in csv.DictReader(StringIO(output.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE):
        word = row.get("text") or ""
        if row.get("level") != "5" or not word.strip():
            continue
        confidence = float(row["conf"])
        if not 0 <= confidence <= 100:
            continue
        key = tuple(row[name] for name in ("page_num", "block_num", "par_num", "line_num"))
        groups.setdefault(key, []).append((word.strip(), confidence / 100))
    return [
        OcrLine(" ".join(word for word, _ in words), min(score for _, score in words))
        for words in groups.values()
    ]


def render_pdf_page(content: bytes, page_index: int) -> bytes:
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(content) as document:
        with closing(document[page_index]) as page:
            width, height = page.get_size()
            if min(width, height) <= 0:
                raise ValueError("PDF page has invalid dimensions.")
            scale = min(2.5, MAX_RENDER_EDGE / max(width, height))
            with closing(page.render(scale=scale, may_draw_forms=False)) as bitmap:
                with bitmap.to_pil() as image, BytesIO() as buffer:
                    image.save(buffer, format="PNG")
                    return buffer.getvalue()


def recognize_page(
    content: bytes, page_index: int, *, executable: str, language: str,
    render: Callable[[bytes, int], bytes] = render_pdf_page,
) -> list[OcrLine]:
    image = render(content, page_index)
    if len(image) > MAX_RENDER_BYTES:
        raise ValueError("Rendered page exceeds the OCR input limit.")
    command = [executable, "stdin", "stdout", "-l", language, "tsv"]
    return tesseract_lines(bounded_ocr_output(command, image))


def bounded_ocr_output(command: list[str], image: bytes) -> bytes:
    with TemporaryFile() as source:
        source.write(image)
        source.seek(0)
        with subprocess.Popen(
            command, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            deadline = time.monotonic() + OCR_TIMEOUT_SECONDS
            captured: list[bytes] = []
            stream = process.stdout
            reader = Thread(target=lambda: captured.append(stream.read(MAX_TSV_BYTES + 1)), daemon=True)
            reader.start()
            try:
                reader.join(max(0, deadline - time.monotonic()))
                if reader.is_alive() or not captured or len(captured[0]) > MAX_TSV_BYTES:
                    raise ValueError("OCR exceeded its output limit or deadline.")
                if process.wait(timeout=max(0, deadline - time.monotonic())):
                    raise ValueError("OCR process failed.")
                return captured[0]
            except subprocess.TimeoutExpired as error:
                raise ValueError("OCR exceeded its deadline.") from error
            finally:
                if process.poll() is None:
                    process.kill()


def local_ocr(language: str = "eng") -> OcrPage | None:
    directories = [Path(entry) for entry in os.get_exec_path() if Path(entry).is_absolute()]
    executable = shutil.which("tesseract", path=os.pathsep.join(map(str, directories)))
    if executable is None or find_spec("pypdfium2") is None:
        return None
    if Path(executable).parent not in directories:
        return None
    return partial(recognize_page, executable=executable, language=language)
