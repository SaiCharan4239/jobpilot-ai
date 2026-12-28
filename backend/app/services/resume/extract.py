"""Turn an uploaded file into plain text. The file is untrusted input."""

import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

import pdfplumber
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.config import get_settings
from app.core.errors import ApiError
from app.services.resume.pdf_text import Line, color_code, join_lines, page_lines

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
    lines: list[Line] = field(default_factory=list)
    pages: int | None = None
    letter: bool = False  # US letter paper, not A4
    serif: bool = False
    rules: bool = False
    margin: float | None = None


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


_SERIF = re.compile(
    r"times|serif|georgia|garamond|cambria|palatino|roman|cmr\d|minion|charter|bookman", re.I
)


def _is_serif(font: str | None) -> bool:
    return bool(font and _SERIF.search(font) and "sans" not in font.casefold())


def _pdf(data: bytes) -> Extracted:
    limit = get_settings().resume_max_pages
    lines: list[dict] = []
    links: list[str] = []
    rules = 0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > limit:
            raise ExtractionError(f"The file has more than {limit} pages.")
        for number, page in enumerate(pdf.pages):
            lines.extend(page_lines(page, number))
            links.extend(h["uri"] for h in page.hyperlinks if h.get("uri"))
            shapes = [*page.lines, *page.rects]
            rules += sum(
                o["x1"] - o["x0"] > 0.6 * page.width and o["bottom"] - o["top"] < 3 for o in shapes
            )
        pages, letter = len(pdf.pages), abs(pdf.pages[0].width - 612) < 3
    fonts = Counter(c.get("fontname") or "" for line in lines for c in line["chars"])
    joined = join_lines(lines)
    return Extracted(
        text="",
        links=links,
        lines=joined,
        pages=pages,
        letter=letter,
        serif=bool(fonts) and _is_serif(fonts.most_common(1)[0][0]),
        rules=rules > 1,
        margin=min((line["x0"] for line in lines), default=None),
    )


def _paragraph(block: Paragraph) -> Line:
    style = block.style
    listed = ((style.name or "") if style else "").startswith("List") or bool(
        block._p.pPr is not None and block._p.pPr.numPr is not None
    )
    bold: list[str] = []
    before = False
    for run in block.runs:
        if not run.text.strip():
            continue
        inherited = style.font.bold if style else None
        is_bold = bool(run.bold if run.bold is not None else inherited)
        if is_bold and before:
            bold[-1] += run.text
        elif is_bold:
            bold.append(run.text)
        before = is_bold
    bold = [" ".join(b.split()) for b in bold]
    text = block.text.strip()
    sized = next((r.font for r in block.runs if r.text.strip()), None)
    size = (sized and sized.size) or (style.font.size if style else None)
    color = (sized and sized.color.rgb) or (style.font.color.rgb if style else None)
    alignment = block.alignment
    if alignment is None and style is not None:
        alignment = style.paragraph_format.alignment
    return Line(
        text=f"• {text}" if listed and text else block.text,
        bold=bold,
        all_bold=bool(text) and bold == [" ".join(text.split())],
        size=size.pt if size else None,
        color=color_code([c / 255 for c in color]) if color else None,
        centered=alignment == WD_ALIGN_PARAGRAPH.CENTER,
        gap="\t" in text,
    )


def _docx(data: bytes) -> Extracted:
    doc = Document(io.BytesIO(data))
    lines: list[Line] = []
    ruled = 0

    def visit(container: object) -> None:
        nonlocal ruled
        for block in container.iter_inner_content():  # type: ignore[attr-defined]
            if isinstance(block, Paragraph):
                for part in block.text.split("\n") if "\n" in block.text else [None]:
                    line = _paragraph(block)
                    if part is not None:  # line breaks inside one paragraph
                        line.text = part
                        line.bold = [b for b in line.bold if b in part]
                    lines.append(line)
                ruled += block._p.find(f".//{qn('w:pBdr')}") is not None
                if block.style is not None:
                    ruled += block.style.element.find(f".//{qn('w:pBdr')}") is not None
            elif isinstance(block, Table):
                for row in block.rows:
                    seen = set()
                    for cell in row.cells:
                        if cell._tc not in seen:  # merged cells repeat
                            seen.add(cell._tc)
                            visit(cell)

    section = doc.sections[0] if doc.sections else None
    if section is not None and not section.header.is_linked_to_previous:
        visit(section.header)
    visit(doc)
    font = doc.styles["Normal"].font
    default = font.size.pt if font.size else None
    for line in lines:
        line.size = line.size or default
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        name = "docProps/app.xml"
        facts = archive.read(name)[:20_000] if name in archive.namelist() else b""
    pages = re.search(rb"<Pages>(\d{1,2})</Pages>", facts)
    names = Counter(r.font.name for p in doc.paragraphs for r in p.runs if r.font.name)
    return Extracted(
        text="",
        links=[r.target_ref for r in doc.part.rels.values() if r.is_external],
        lines=lines,
        pages=int(pages.group(1)) or None if pages else None,
        letter=bool(section and section.page_width and abs(section.page_width.pt - 612) < 3),
        serif=_is_serif(names.most_common(1)[0][0] if names else font.name),
        rules=ruled > 1,
        margin=section.left_margin.pt if section and section.left_margin else None,
    )


def extract(data: bytes, content_type: str) -> Extracted:
    try:
        result = _pdf(data) if content_type == PDF else _docx(data)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(
            "The file could not be read. It may be damaged or password-protected."
        ) from exc
    for line in result.lines:
        line.text = line.text.replace("\x00", "")
    result.lines = [line for line in result.lines if line.text.strip()]
    result.text = "\n".join(line.text for line in result.lines).strip()
    if len(result.text) < 40:
        raise ExtractionError(
            "No readable text was found. Scanned or image-only resumes are not supported yet; "
            "upload a version with selectable text."
        )
    if len(result.text) > MAX_TEXT:
        raise ExtractionError("The file contains too much text for a resume.")
    result.links = [u for u in result.links if u.startswith(("http://", "https://"))]
    return result
