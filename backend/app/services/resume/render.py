"""Single-column, text-only documents that applicant tracking systems can read."""

import io
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Pt
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.core.config import get_settings
from app.schemas.resume import ResumeContent

# (kind, text), where kind is one of: name, line, heading, title, text, bullet
Block = tuple[str, str]


def _join(*values: str | None, sep: str = " | ") -> str:
    return sep.join(v for v in values if v)


def _dates(start: str | None, end: str | None, is_current: bool = False) -> str:
    return _join(start, end or ("Present" if is_current else None), sep=" – ")


def layout(c: ResumeContent) -> list[Block]:
    blocks: list[Block] = []

    def add(kind: str, text: str | None) -> None:
        if text:
            blocks.append((kind, text))

    add("name", c.full_name)
    add("line", c.headline)
    add("line", _join(c.email, c.phone, c.location))
    add("line", _join(*c.links))
    if c.summary:
        add("heading", "Summary")
        add("text", c.summary)
    if c.skills:
        add("heading", "Skills")
        add("text", ", ".join(c.skills))
    if c.experience:
        add("heading", "Experience")
        for job in c.experience:
            add("title", _join(job.title, job.company, sep=", "))
            add("line", _join(job.location, _dates(job.start_date, job.end_date, job.is_current)))
            for point in job.highlights:
                add("bullet", point)
    if c.projects:
        add("heading", "Projects")
        for project in c.projects:
            add("title", project.name)
            add("text", project.description)
            if project.technologies:
                add("line", "Technologies: " + ", ".join(project.technologies))
            add("line", project.url)
    if c.education:
        add("heading", "Education")
        for school in c.education:
            add("title", _join(school.degree, school.specialization, sep=", "))
            add("line", _join(school.institution, _dates(school.start_date, school.end_date)))
            add("line", school.grade)
            for point in school.achievements:
                add("bullet", point)
    if c.certifications:
        add("heading", "Certifications")
        for cert in c.certifications:
            add("bullet", _join(cert.name, cert.issuer, cert.date, sep=", "))
    if c.achievements:
        add("heading", "Achievements")
        for point in c.achievements:
            add("bullet", point)
    if c.languages:
        add("heading", "Languages")
        add("text", ", ".join(c.languages))
    return blocks


def _fonts() -> tuple[str, str]:
    """A Unicode font if installed, so names such as "Łukasz" survive."""
    folder = Path(get_settings().pdf_font_dir)
    regular, bold = folder / "DejaVuSans.ttf", folder / "DejaVuSans-Bold.ttf"
    if not (regular.exists() and bold.exists()):
        return "Helvetica", "Helvetica-Bold"
    if "ResumeSans" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("ResumeSans", regular))
        pdfmetrics.registerFont(TTFont("ResumeSans-Bold", bold))
    return "ResumeSans", "ResumeSans-Bold"


def to_pdf(content: ResumeContent) -> bytes:
    regular, bold = _fonts()

    def style(kind: str, font: str, size: float, **extra: float) -> ParagraphStyle:
        return ParagraphStyle(kind, fontName=font, fontSize=size, leading=size * 1.4, **extra)

    styles = {
        "name": style("name", bold, 17, spaceAfter=3),
        "line": style("line", regular, 9, spaceAfter=2),
        "heading": style("heading", bold, 11.5, spaceBefore=11, spaceAfter=4, keepWithNext=1),
        "title": style("title", bold, 9.5, spaceBefore=5, keepWithNext=1),
        "text": style("text", regular, 9, spaceAfter=2),
        "bullet": style("bullet", regular, 9, leftIndent=12, bulletIndent=2, spaceAfter=1.5),
    }
    story = [
        Paragraph(escape(text), styles[kind], bulletText="•" if kind == "bullet" else None)
        for kind, text in layout(content)
    ]
    out = io.BytesIO()
    SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=48,
        rightMargin=48,
        topMargin=44,
        bottomMargin=44,
        title=content.full_name or "Resume",
        author=content.full_name or "",
    ).build(story)
    return out.getvalue()


def to_docx(content: ResumeContent) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.styles["Normal"].paragraph_format.space_after = Pt(2)
    for kind, text in layout(content):
        if kind == "name":
            doc.add_heading(text, level=0)
        elif kind == "heading":
            doc.add_heading(text, level=1)
        elif kind == "title":
            doc.add_paragraph().add_run(text).bold = True
        elif kind == "bullet":
            doc.add_paragraph(text, style="List Bullet")
        else:
            doc.add_paragraph(text)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
