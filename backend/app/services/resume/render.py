"""Text-only documents that applicant tracking systems can read.

They follow the look of the uploaded file: its headings and their order, fonts, sizes and number
of pages. Without a file to follow, they use a plain layout.
"""

import io
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from reportlab.lib.colors import HexColor, black
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Table,
)

from app.core.config import get_settings
from app.schemas.resume import Education, Experience, ResumeContent, ResumeStyle

DEFAULT_TITLES = {
    "summary": "Summary",
    "skills": "Skills",
    "experience": "Experience",
    "projects": "Projects",
    "education": "Education",
    "certifications": "Certifications",
    "achievements": "Achievements",
    "languages": "Languages",
}
_LABEL = re.compile(r"^([A-Z][^:,;|]{1,58}:)(\s+.*)$", re.S)

Span = tuple[str, str]  # text, and its style: "", "b" or "i"


@dataclass
class Block:
    kind: str  # name, headline, contact, heading, title, line, text, bullet
    spans: list[Span]
    right: str | None = None
    keep: bool = False  # on one page with the next block

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.spans)


def _join(*values: str | None, sep: str = " | ") -> str:
    return sep.join(v for v in values if v)


def _dates(start: str | None, end: str | None, is_current: bool = False) -> str:
    return _join(start, end or ("Present" if is_current else None), sep=" – ")


def _emphasise(text: str, phrases: list[str]) -> list[Span]:
    """Put the phrases that were bold in the uploaded file in bold."""
    words = sorted({p for p in phrases if p}, key=len, reverse=True)
    if not words:
        return [(text, "")]
    pattern = re.compile(rf"(?<!\w)({'|'.join(map(re.escape, words))})(?!\w)")
    return [(t, "b" if i % 2 else "") for i, t in enumerate(pattern.split(text)) if t]


def _labelled(text: str, style: ResumeStyle) -> list[Span]:
    if style.bold_labels and (m := _LABEL.match(text)):
        return [(m.group(1), "b"), *_emphasise(m.group(2), style.bold_points)]
    return _emphasise(text, style.bold_points)


def _bare(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


def layout(c: ResumeContent) -> list[Block]:
    style = c.style or ResumeStyle()
    blocks: list[Block] = []

    def add(kind: str, text: str | list[Span] | None, right: str = "", keep: bool = False) -> None:
        spans = [(text, "")] if isinstance(text, str) else text or []
        if any(t for t, _ in spans) or right:
            blocks.append(Block(kind, spans, right or None, keep))

    def entry(first: str | None, second: str | None, place: str | None, dates: str) -> None:
        """The lines above the points of a job or a degree."""
        if style.one_line:
            add("title", _join(first, second, place, dates), keep=True)
        elif style.dates_right:
            add("title", first or second, dates, keep=True)
            add("line", _join(second if first else None, place), keep=True)
        else:
            add("title", _join(first, second, sep=", "), keep=True)
            add("line", _join(place, dates), keep=True)

    def job(e: Experience) -> None:
        names = (e.company, e.title) if style.company_first else (e.title, e.company)
        entry(*names, e.location, _dates(e.start_date, e.end_date, e.is_current))
        add("line", [(e.team, "i")] if e.team else None, keep=True)
        for point in e.highlights:
            add("bullet", _labelled(point, style))

    def school(e: Education) -> None:
        degree = _join(e.degree, e.specialization, sep=", ")
        dates = _dates(e.start_date, e.end_date)
        if style.one_line:
            rest = _join(e.institution, dates, e.grade)
            add("text", [(degree, "b"), (f" | {rest}" if degree and rest else rest, "")])
        elif style.dates_right:
            add("title", degree or e.institution, dates, keep=True)
            add("line", _join(e.institution if degree else None, e.grade))
        else:
            add("title", degree, keep=True)
            add("line", _join(e.institution, dates))
            add("line", e.grade)
        for point in e.achievements:
            add("bullet", _labelled(point, style))

    def section(key: str, title: str, bullets: bool) -> None:
        start = len(blocks)
        point = "bullet" if bullets else "text"
        if key == "summary" and c.summary:
            add("text", _emphasise(c.summary, style.bold_summary))
        elif key == "skills" and c.skill_groups:
            for group in c.skill_groups:
                name = [(f"{group.name}: ", "b")] if group.name else []
                add(point if style.sections else "text", [*name, (", ".join(group.skills), "")])
        elif key == "skills":
            add("text", ", ".join(c.skills))
        elif key == "experience":
            for e in c.experience:
                job(e)
        elif key == "projects":
            for project in c.projects:
                add("title", project.name, keep=True)
                add("text", project.description)
                if project.technologies:
                    add("line", "Technologies: " + ", ".join(project.technologies))
                add("line", project.url and _bare(project.url))
        elif key == "education":
            for e in c.education:
                school(e)
        elif key == "certifications":
            for cert in c.certifications:
                add(point, _join(cert.name, cert.issuer, cert.date, sep=", "))
        elif key == "achievements":
            for item in c.achievements:
                add(point, item)
        elif key == "languages":
            add("text", ", ".join(c.languages))
        elif key == "extra":
            for extra in c.extra_sections:
                for item in extra.items if extra.title == title else []:
                    add(point, item)
        if len(blocks) > start:
            blocks.insert(start, Block("heading", [(title, "")], keep=True))

    add("name", c.full_name)
    add("headline", c.headline)
    contact = _join(c.location, c.email, c.phone, *map(_bare, c.links[:1]))
    add("contact", contact)
    add("contact", _join(*map(_bare, c.links[1:])))

    shown = set()
    for s in style.sections:
        section(s.key, s.title, s.bullets)
        shown.add(s.title if s.key == "extra" else s.key)
    for key, title in DEFAULT_TITLES.items():
        if key not in shown:
            section(key, title, key in ("certifications", "achievements"))
    for title in dict.fromkeys(e.title for e in c.extra_sections):
        if title not in shown:
            section("extra", title, True)
    return blocks


@dataclass
class Sizes:
    """All measures in points."""

    body: float
    margin: float
    leading: float = 1.23  # line height, as a multiple of the font size
    space: float = 1.0  # multiplies the space between paragraphs
    vertical: float = 34
    fits: bool = field(default=True)

    def font(self, kind: str) -> float:
        factor = {"name": 1.78, "headline": 1.1, "heading": 1.17, "title": 1.06}.get(kind, 1)
        return round(self.body * factor, 2)

    def before(self, kind: str) -> float:
        return {"heading": 6, "title": 2.5}.get(kind, 0) * self.space

    def after(self, kind: str) -> float:
        spaces = {"name": 3, "headline": 1.5, "heading": 3.5, "title": 1, "line": 1}
        return spaces.get(kind, 1.8) * self.space


# Regular, bold and italic of fonts that contain more than Western European letters.
_FAMILIES = {
    "sans": ("liberation/LiberationSans-{}.ttf", ("Helvetica", "Helvetica-Bold")),
    "serif": ("liberation/LiberationSerif-{}.ttf", ("Times-Roman", "Times-Bold")),
}
_BUILT_IN_ITALIC = {"sans": "Helvetica-Oblique", "serif": "Times-Italic"}


def _register(name: str, path: Path) -> str | None:
    if name not in pdfmetrics.getRegisteredFontNames():
        if not path.exists():
            return None
        pdfmetrics.registerFont(TTFont(name, path))
    return name


@lru_cache
def _fonts(family: str) -> dict[str, list[str]]:
    """For each style, the fonts to try for a character, so names such as "Łukasz" survive."""
    folder = Path(get_settings().pdf_font_dir)
    pattern, (regular, bold) = _FAMILIES[family]
    built_in = {"": regular, "b": bold, "i": _BUILT_IN_ITALIC[family]}
    out = {}
    for style, face in (("", "Regular"), ("b", "Bold"), ("i", "Italic")):
        own = _register(f"Resume-{family}-{face}", folder / pattern.format(face))
        spare = "DejaVuSans-Bold.ttf" if style == "b" else "DejaVuSans.ttf"
        fallback = _register(f"Resume-spare-{face}", folder / "dejavu" / spare)
        out[style] = [f for f in (own or built_in[style], fallback) if f]
    return out


def _has(font: str, char: str) -> bool:
    face = pdfmetrics.getFont(font).face
    if hasattr(face, "charToGlyph"):
        return ord(char) in face.charToGlyph
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def _markup(spans: list[Span], fonts: dict[str, list[str]], bold: bool) -> str:
    out: list[str] = []
    for text, style in spans:
        choices = fonts["b" if bold and not style else style]
        current, run = "", ""
        for char in f"{text}\0":
            font = next((f for f in choices if _has(f, char)), choices[0])
            if char != "\0" and (font == current or char.isspace()) and current:
                run += char
                continue
            if run:
                out.append(f'<font name="{current}">{escape(run)}</font>')
            current, run = font, char
    return "".join(out)


_BOLD = {"name", "headline", "heading", "title"}


def _story(blocks: list[Block], style: ResumeStyle, sizes: Sizes, width: float) -> list[Flowable]:
    fonts = _fonts(style.font)
    accent = HexColor(style.accent) if style.accent else black

    def paragraph_style(kind: str, **more: object) -> ParagraphStyle:
        size = sizes.font(kind)
        centered = style.centered and kind in ("name", "headline", "contact")
        point = {"leftIndent": size * 1.15, "bulletIndent": size * 0.2} if kind == "bullet" else {}
        values = {
            "fontName": fonts["b" if kind in _BOLD else ""][0],
            "fontSize": size,
            "leading": size * sizes.leading,
            "spaceBefore": sizes.before(kind),
            "spaceAfter": 0 if kind == "heading" and style.rules else sizes.after(kind),
            "alignment": TA_CENTER if centered else 0,
            "textColor": accent if kind in ("name", "heading") else black,
            "bulletFontName": fonts[""][0],
            "bulletFontSize": size,
            **point,
        }
        return ParagraphStyle(kind, **{**values, **more})

    styles = {b.kind: paragraph_style(b.kind) for b in blocks}
    story: list[Flowable] = []
    held: list[Flowable] = []
    for b in blocks:
        bullet = "•" if b.kind == "bullet" else None
        text = _markup(b.spans, fonts, b.kind in _BOLD)
        parts: list[Flowable]
        if b.right:
            dates = _markup([(b.right, "")], fonts, False)
            plain = paragraph_style("line", alignment=TA_RIGHT, spaceAfter=0)
            room = max(110, pdfmetrics.stringWidth(b.right, plain.fontName, plain.fontSize) + 8)
            cells = [Paragraph(text, styles[b.kind]), Paragraph(dates, plain)]
            table = Table([cells], colWidths=[width - room, room])
            table.setStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), sizes.before(b.kind)),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
            parts = [table]
        else:
            parts = [Paragraph(text, styles[b.kind], bulletText=bullet)]
        if b.kind == "heading" and style.rules:
            rule = HRFlowable(
                width="100%",
                thickness=0.7,
                color=accent,
                spaceBefore=1.5 * sizes.space,
                spaceAfter=sizes.after("heading"),
            )
            parts.append(rule)
        held += parts
        if not b.keep:
            story.append(KeepTogether(held) if len(held) > 1 else held[0])
            held = []
    return story + held


def _build(content: ResumeContent, blocks: list[Block], sizes: Sizes) -> tuple[bytes, int]:
    style = content.style or ResumeStyle()
    paper = LETTER if style.paper == "letter" else A4
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=paper,
        # The frame of the page adds 6 points on each side.
        leftMargin=sizes.margin - 6,
        rightMargin=sizes.margin - 6,
        topMargin=sizes.vertical - 6,
        bottomMargin=sizes.vertical - 6,
        title=content.full_name or "Resume",
        author=content.full_name or "",
    )
    doc.build(_story(blocks, style, sizes, paper[0] - 2 * sizes.margin))
    return out.getvalue(), doc.page


def _fit(content: ResumeContent, blocks: list[Block]) -> tuple[bytes, Sizes]:
    """Keep to the number of pages of the uploaded file, by small steps down to 8 points."""
    style = content.style or ResumeStyle()
    body = style.font_size or 9.5
    margin = style.margin or 48
    first = Sizes(body, margin, vertical=min(margin, 40) if style.margin else 44)
    result, pages = _build(content, blocks, first)
    if not style.pages or pages <= style.pages:
        return result, first
    smallest = min(body, 8)
    steps = [
        Sizes(body, margin, 1.2, 0.8, 32),
        Sizes(body, min(margin, 42), 1.18, 0.6, 28),
        *(
            Sizes(max(smallest, body - less), min(margin, 40), 1.17, 0.5, 26)
            for less in (0.25, 0.5, 0.75, 1, 1.5, 2, 3)
        ),
    ]
    for sizes in steps:
        smaller, pages = _build(content, blocks, sizes)
        if pages <= style.pages:
            return smaller, sizes
    first.fits = False  # better one more page than text that nobody can read
    return result, first


def to_pdf(content: ResumeContent) -> bytes:
    return _fit(content, layout(content))[0]


def _rule_below(paragraph, color: str) -> None:
    borders = OxmlElement("w:pBdr")
    line = OxmlElement("w:bottom")
    for name, value in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", color)):
        line.set(qn(f"w:{name}"), value)
    borders.append(line)
    # The schema wants the borders before spacing and alignment.
    properties = paragraph._p.get_or_add_pPr()
    following = [c for c in properties if c.tag not in (qn("w:pStyle"), qn("w:keepNext"))]
    if following:
        following[0].addprevious(borders)
    else:
        properties.append(borders)


def to_docx(content: ResumeContent) -> bytes:
    style = content.style or ResumeStyle()
    blocks = layout(content)
    sizes = _fit(content, blocks)[1]
    paper = LETTER if style.paper == "letter" else A4
    accent = (style.accent or "#000000")[1:]
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Pt(paper[0]), Pt(paper[1])
    page.left_margin = page.right_margin = Pt(sizes.margin)
    page.top_margin = page.bottom_margin = Pt(sizes.vertical)
    font = "Times New Roman" if style.font == "serif" else "Arial"
    named = {"name": "Title", "heading": "Heading 1", "bullet": "List Bullet"}
    for name in ("Normal", *named.values()):
        s = doc.styles[name]
        s.font.name = font
        fonts = s.element.get_or_add_rPr().get_or_add_rFonts()
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{theme}"), None)
        for old in s.element.findall(f".//{qn('w:pBdr')}"):
            old.getparent().remove(old)
    for b in blocks:
        p = doc.add_paragraph(style=named.get(b.kind))
        size = sizes.font(b.kind)
        layout_ = p.paragraph_format
        if b.kind == "heading" and style.rules:
            _rule_below(p, accent)
        layout_.space_before = Pt(sizes.before(b.kind))
        layout_.space_after = Pt(sizes.after(b.kind))
        layout_.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        layout_.line_spacing = Pt(round(size * sizes.leading, 1))
        layout_.keep_with_next = b.keep or None
        if b.kind == "bullet":
            layout_.left_indent = Pt(size * 1.15)
            layout_.first_line_indent = Pt(-size * 0.95)
            layout_.tab_stops.add_tab_stop(Pt(size * 1.15))
        if style.centered and b.kind in ("name", "headline", "contact"):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        spans = [*b.spans]
        if b.right:
            layout_.tab_stops.add_tab_stop(Pt(paper[0] - 2 * sizes.margin), WD_TAB_ALIGNMENT.RIGHT)
        for text, look in spans:
            run = p.add_run(text)
            run.bold = look == "b" or b.kind in _BOLD
            run.italic = look == "i"
            run.font.size = Pt(size)
            colored = b.kind in ("name", "heading")
            run.font.color.rgb = RGBColor.from_string(accent.upper() if colored else "000000")
        if b.right:
            run = p.add_run(f"\t{b.right}")
            run.font.size = Pt(sizes.body)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
