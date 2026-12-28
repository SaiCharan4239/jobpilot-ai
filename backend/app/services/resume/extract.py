"""Turn an uploaded file into plain text. The file is untrusted input."""

import io
import zipfile
from dataclasses import dataclass

import pdfplumber
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.config import get_settings
from app.core.errors import ApiError
from app.services.resume.pdf_text import join_lines, page_lines

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX_UNPACKED = 60 * 1024 * 1024
MAX_TEXT = 200_000


class ExtractionError(Exception):
    """Message is shown to the person who uploaded the file."""


@dataclass
class Extracted:
    text: str
    links: list[str]


def detect_type(data: bytes) -> str:
    """Identify the file by its bytes. The name and declared type are not trusted."""
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    if sum(i.file_size for i in archive.infolist()) > MAX_DOCX_UNPACKED:
                        raise ApiError(413, "file_too_large", "This document is too large.")
                    return DOCX
        except zipfile.BadZipFile:
            pass
    raise ApiError(415, "unsupported_file", "Upload a PDF or a Word .docx file.")


def _pdf(data: bytes) -> Extracted:
    limit = get_settings().resume_max_pages
    lines: list[dict] = []
    links: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > limit:
            raise ExtractionError(f"The file has more than {limit} pages.")
        for number, page in enumerate(pdf.pages):
            lines.extend(page_lines(page, number))
            links.extend(h["uri"] for h in page.hyperlinks if h.get("uri"))
    return Extracted("\n".join(join_lines(lines)), links)


def _docx(data: bytes) -> Extracted:
    doc = Document(io.BytesIO(data))
    lines: list[str] = []

    def visit(container: object) -> None:
        for block in container.iter_inner_content():  # type: ignore[attr-defined]
            if isinstance(block, Paragraph):
                style = (block.style.name or "") if block.style else ""
                bullet = style.startswith("List") and block.text.strip()
                lines.append(f"• {block.text}" if bullet else block.text)
            elif isinstance(block, Table):
                for row in block.rows:
                    seen = set()
                    for cell in row.cells:
                        if cell._tc not in seen:  # merged cells repeat
                            seen.add(cell._tc)
                            visit(cell)

    header = doc.sections[0].header if doc.sections else None
    if header is not None and not header.is_linked_to_previous:
        visit(header)
    visit(doc)
    links = [r.target_ref for r in doc.part.rels.values() if r.is_external]
    return Extracted("\n".join(lines), links)


def extract(data: bytes, content_type: str) -> Extracted:
    try:
        result = _pdf(data) if content_type == PDF else _docx(data)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(
            "The file could not be read. It may be damaged or password-protected."
        ) from exc
    result.text = result.text.replace("\x00", "").strip()
    if len(result.text) < 40:
        raise ExtractionError(
            "No readable text was found. Scanned or image-only resumes are not supported yet; "
            "upload a version with selectable text."
        )
    if len(result.text) > MAX_TEXT:
        raise ExtractionError("The file contains too much text for a resume.")
    result.links = [u for u in result.links if u.startswith(("http://", "https://"))]
    return result
