"""The parts of a profile that matching uses. Name, contact details and so on stay out."""

import re
from dataclasses import dataclass
from datetime import date

from app.schemas.profile import MatchWeights, Preferences, ProfileDocument
from app.services.matching.analyze import education_level
from app.services.matching.skills import canonical, find_skills

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    )
}


@dataclass
class Person:
    skills: list[str]  # canonical names
    years: float | None
    education_level: int | None
    education: list[str]
    titles: list[str]
    summary: str  # for text similarity
    document: ProfileDocument
    preferences: Preferences
    weights: MatchWeights
    version_no: int


def _month(text: str | None, end: bool = False) -> int | None:
    """Months since year 0 for dates as people write them: `Mar 2021`, `03/2021`, `2021-03`."""
    if not text:
        return None
    if re.search(r"present|current|now|today|ongoing", text, re.I):
        return date.today().year * 12 + date.today().month
    year = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", text)
    if not year:
        return None
    word = re.search(rf"\b({'|'.join(_MONTHS)})", text, re.I)
    rest = text.replace(year[0], " ", 1)
    number = re.search(r"(?<!\d)(0?[1-9]|1[0-2])(?!\d)", rest)
    month = _MONTHS[word[1].lower()] if word else int(number[1]) if number else None
    if month is None:
        month = 12 if end else 1
    return int(year[0]) * 12 + month


def years_of_experience(document: ProfileDocument) -> float | None:
    """Stated total, or else the time covered by the jobs, counting overlaps once."""
    if document.personal.total_experience_years is not None:
        return document.personal.total_experience_years
    spans = []
    for job in document.experience:
        start = _month(job.start_date)
        end = _month("present" if job.is_current else job.end_date, end=True)
        if start and end and end >= start:
            spans.append((start, end + 1))
    if not spans:
        return None
    total, reached = 0, 0
    for start, end in sorted(spans):
        total += max(0, end - max(start, reached))
        reached = max(reached, end)
    return round(total / 12, 1)


def describe(document: ProfileDocument, preferences: Preferences, version_no: int) -> Person:
    listed = [*document.skills.technical, *document.skills.functional]
    listed += [t for p in document.projects for t in p.technologies]
    work = "\n".join(
        [
            document.personal.headline or "",
            document.personal.summary or "",
            *(line for job in document.experience for line in [job.title or "", *job.highlights]),
            *(f"{p.name}. {p.description or ''}" for p in document.projects),
            *(c.name for c in document.certifications),
        ]
    )
    skills = [canonical(s) for s in listed] + find_skills("\n".join(listed)) + find_skills(work)
    unique = {s.casefold(): s for s in reversed(skills)}
    education = [
        " in ".join(p for p in (e.degree, e.specialization) if p) for e in document.education
    ]
    levels = [n for e in education if (n := education_level(e)) is not None]
    titles = [document.personal.headline or "", *(job.title or "" for job in document.experience)]
    return Person(
        skills=list(reversed(unique.values())),
        years=years_of_experience(document),
        education_level=max(levels, default=None),
        education=[e for e in education if e],
        titles=list(dict.fromkeys(t for t in titles if t))[:6],
        summary=" ".join([". ".join(t for t in titles[:3] if t), ", ".join(listed[:30]), work]),
        document=document,
        preferences=preferences,
        weights=preferences.match_weights or MatchWeights(),
        version_no=version_no,
    )
