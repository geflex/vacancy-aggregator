"""A resume file as the input of a cover letter (spec 015 §4.1).

TXT and MD go as text; a PDF goes as a file to models that take one, otherwise as the text
extracted from it. Other formats are not supported for generation.
"""

import io
import logging
from pathlib import Path
from typing import Literal

type FileKind = Literal["text", "pdf", "unsupported"]

TEXT_EXTENSIONS = {".txt", ".md"}
UNSUPPORTED = "для генерации — PDF, TXT, MD или TEX"
NO_TEXT_LAYER = "в PDF нет текстового слоя"


class ResumeFileError(Exception):
    pass


def kind(filename: str) -> FileKind:
    ext = Path(filename).suffix.lower()
    if ext in TEXT_EXTENSIONS:
        return "text"
    if ext == ".pdf":
        return "pdf"
    return "unsupported"


def text_of(content: bytes) -> str:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ResumeFileError("файл резюме — не текст в UTF-8") from exc
    if not text.strip():
        raise ResumeFileError("файл резюме пустой")
    return text


def pdf_text(content: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # noisy about harmless quirks
    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)
    except (PdfReadError, ValueError) as exc:
        raise ResumeFileError(f"не удалось прочитать PDF: {exc}") from exc
    if not text.strip():
        raise ResumeFileError(NO_TEXT_LAYER)
    return text.strip()
