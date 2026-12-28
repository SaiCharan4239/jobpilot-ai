"""Divide a resume at its headings, and describe its look."""

import re
from collections import Counter
from dataclasses import dataclass, field

from app.schemas.resume import ResumeContent, ResumeStyle, SectionStyle
from app.services.resume.extract import Extracted
from app.services.resume.pdf_text import BULLETS, Line

_AWARD = r"awards?|achievements?|accomplishments?|honou?rs?|recognitions?|publications?"
SECTIONS = {
    "summary": r"(professional |career |executive )?(summary|profile|objective)|about( me)?",
    "experience": r"(professional |work |relevant |employment )?(experience|history)|employment",
    "education": r"education( and training)?|academic (background|qualifications)|qualifications",
    "skills": r"((technical|core|key|professional) )?(skills|competencies|expertise)"
    r"( (and|&) (tools|technologies|competencies))?|technologies",
    "projects": r"((personal|academic|key|selected|relevant) )?projects",
    "certifications": r"(licen[sc]es (and|&) )?certifications?|certificates"
    r"|courses (and|&) certifications",
    "achievements": rf"((key|professional) )?({_AWARD})(\s*(,|and|&)\s*({_AWARD}))*",
    "languages": r"languages",
    "extra": r"references|interests|hobbies|volunteer(ing)?( (experience|work))?|extracurricular.*",
}
_HEADINGS = {name: re.compile(rf"^({pattern})$", re.I) for name, pattern in SECTIONS.items()}
BULLET = re.compile(rf"^\s*(?:[{re.escape(BULLETS)}\uf0b7]|o(?=\s+[A-Z]))\s+")
LABEL = re.compile(r"^[A-Z][^:,;|]{1,58}:(?:\s+|$)")
_YEAR = re.compile(r"\b(19|20)\d\d\b")


@dataclass
class Section:
    key: str
    title: str
    lines: list[Line] = field(default_factory=list)


def _known(text: str) -> str | None:
    words = re.sub(r"[^A-Za-z&,\s]", "", text).strip(" ,")
    if not words or len(words) > 45 or BULLET.match(text):
        return None
    return next((name for name, p in _HEADINGS.items() if p.match(words)), None)


def _look(line: Line) -> tuple:
    return line.all_bold, line.size, line.color, line.text.isupper()


def divide(lines: list[Line]) -> tuple[list[Line], list[Section]]:
    """The lines above the first heading, and the sections in their order.

    Headings with an unusual name are recognised by looking like the others.
    """
    known = {i: key for i, line in enumerate(lines) if (key := _known(line.text))}
    looks = Counter(_look(lines[i]) for i in known)
    body = Counter()
    for line in lines:
        body[line.size] += len(line.text)
    usual = body.most_common(1)[0][0] if body else None
    if looks and looks.most_common(1)[0][1] >= 2:
        look = looks.most_common(1)[0][0]
        _, size, _, upper = look
        if upper or (size and usual and size > 1.05 * usual):
            others = [
                i
                for i, line in enumerate(lines)
                if i > min(known)
                and i not in known
                and _look(line) == look
                and 2 < len(line.text) <= 45
                and not BULLET.match(line.text)
                and not line.gap
                and not re.search(r"[|@\d]", line.text)
                and not (i + 1 < len(lines) and _YEAR.search(lines[i + 1].text))
            ]
            known |= dict.fromkeys(others, "extra")
    top: list[Line] = []
    sections: list[Section] = []
    for i, line in enumerate(lines):
        if i in known:
            sections.append(Section(known[i], line.text.strip(" :")))
        elif sections:
            sections[-1].lines.append(line)
        else:
            top.append(line)
    return top, [s for s in sections if s.lines]


def _squash(text: str | None) -> str:
    return "".join(ch for ch in (text or "").casefold() if ch.isalnum())


def style_of(source: Extracted, content: ResumeContent) -> ResumeStyle:
    top, sections = divide(source.lines)
    sizes: Counter[float] = Counter()
    for line in source.lines:
        if line.size:
            sizes[line.size] += len(line.text)
    headings = {s.title for s in sections}
    colors = Counter(line.color for line in source.lines if line.text.strip(" :") in headings)
    accent = colors.most_common(1)[0][0] if colors else None

    seen: dict[tuple[str, str], SectionStyle] = {}
    for s in sections:
        bullets = any(BULLET.match(line.text) for line in s.lines)
        name = (s.key, s.title if s.key == "extra" else "")
        seen.setdefault(name, SectionStyle(key=s.key, title=s.title[:200], bullets=bullets))  # type: ignore[arg-type]

    style = ResumeStyle(
        sections=list(seen.values())[:30],
        pages=source.pages,
        paper="letter" if source.letter else "a4",
        font="serif" if source.serif else "sans",
        font_size=min(16, max(6, sizes.most_common(1)[0][0])) if sizes else None,
        margin=min(108, max(18, source.margin)) if source.margin else None,
        accent=accent if accent not in (None, "#000000", "#ffffff") else None,
        centered=bool(top and top[0].centered),
        rules=source.rules,
    )
    work = [line for s in sections if s.key == "experience" for line in s.lines]
    points = [line for line in work if BULLET.match(line.text)]
    labelled = [p for p in points if LABEL.match(BULLET.sub("", p.text)) and p.bold]
    style.bold_labels = len(labelled) > len(points) / 3
    style.bold_points = _phrases(points, labels=False)
    style.bold_summary = _phrases([ln for s in sections if s.key == "summary" for ln in s.lines])
    _entry_style(style, content, work)
    return style


def _phrases(lines: list[Line], labels: bool = True) -> list[str]:
    found = [
        phrase.strip(" ,;.")
        for line in lines
        if not line.all_bold
        for phrase in line.bold
        if labels or not phrase.endswith(":")
    ]
    kept = [p for p in dict.fromkeys(found) if len(p) > 1 and any(c.isalnum() for c in p)]
    return [p[:200] for p in kept][:60]


def _entry_style(style: ResumeStyle, content: ResumeContent, work: list[Line]) -> None:
    """How the first job is written: which comes first, and on how many lines."""
    job = next((e for e in content.experience if e.company and e.title and e.start_date), None)
    if job is None:
        return
    company, title, start = map(_squash, (job.company, job.title, job.start_date))

    def find(value: str) -> tuple[int, int] | None:
        for i, line in enumerate(work):
            if (at := _squash(line.text).find(value)) >= 0:
                return i, at
        return None

    places = find(company), find(title), find(start)
    if not all(places):
        return
    where_company, where_title, where_date = places  # type: ignore[misc]
    style.company_first = where_company < where_title  # type: ignore[operator]
    style.dates_right = work[where_date[0]].gap  # type: ignore[index]
    style.one_line = (
        where_company[0] == where_title[0] == where_date[0]  # type: ignore[index]
        and not style.dates_right
    )
