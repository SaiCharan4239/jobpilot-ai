"""What a job posting asks for, read by rules. Claude can refine it later (see claude.py)."""

import re

from pydantic import BaseModel, Field

from app.models import Job
from app.services.discovery.describe import level_of
from app.services.matching.skills import find_skills
from app.services.visa.statements import Statement, find_statements

VERSION = 1  # raise it when these rules change, so that stored results are made again
_LEVEL_WORDS = (
    (4, r"ph\.?\s?d|doctora(te|l)|dphil"),
    (3, r"master'?s?|m\.?sc|m\.?tech|mba|m\.?eng|postgraduate|ll\.?m|m\.?a\b"),
    (
        2,
        r"bachelor'?s?|b\.?sc|b\.?tech|b\.?e\b|b\.?eng|b\.?com|b\.?a\b|undergraduate degree|"
        r"university degree|college degree|4-year degree|degree|ll\.?b|b\.?s\b",
    ),
    (1, r"diploma|associate'?s? degree|vocational|apprenticeship"),
    (0, r"high school|secondary school|ged|a-levels"),
)
_ALTERNATIVE = re.compile(
    r"equivalent|or (relevant|comparable|related|similar|practical)|preferred|a plus|ideally|"
    r"nice to have|bonus",
    re.I,
)


class Requirements(BaseModel):
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    # False: skills are taken from the whole text, because it has no clear list of requirements.
    clear_sections: bool = False
    min_years: int | None = None
    education_level: int | None = None  # 0 school, 1 diploma, 2 bachelor, 3 master, 4 doctorate
    education_text: str | None = None
    education_flexible: bool = False  # equivalent experience is accepted
    level: str | None = None
    domain: str | None = None
    statements: list[Statement] = Field(default_factory=list)


def source_hash(job: Job) -> str:
    return f"{VERSION}:{job.dedupe_key}"


def education_level(text: str, lowest: bool = False) -> int | None:
    """Level named in a text. `lowest`: the least that is accepted, for requirements."""
    found = [n for n, words in _LEVEL_WORDS if re.search(rf"(?<!\w)(?:{words})(?!\w)", text, re.I)]
    if not found:
        return None
    return min(found) if lowest else max(found)


def level_from_years(years: int | None) -> str | None:
    if years is None:
        return None
    return "entry" if years < 2 else "mid" if years < 5 else "senior"


def analyze(job: Job) -> Requirements:
    text = job.description or ""
    required = find_skills("\n".join(job.required))
    preferred = [s for s in find_skills("\n".join(job.preferred)) if s not in required]
    clear = len(required) >= 2
    if not clear:
        required = list(dict.fromkeys(required + find_skills(f"{job.title}\n{text}")))
        required = [s for s in required if s not in preferred]
    education = job.education or ""
    return Requirements(
        required_skills=required[:40],
        preferred_skills=preferred[:40],
        clear_sections=clear,
        min_years=job.min_years,
        education_level=education_level(education, lowest=True),
        education_text=job.education,
        education_flexible=bool(_ALTERNATIVE.search(education)),
        level=level_of(job.title) or level_from_years(job.min_years),
        statements=find_statements(text),
    )


def text_for_similarity(job: Job, requirements: Requirements) -> str:
    """The part of a posting that describes the work, without the company's introduction."""
    lines = job.required or [
        line[2:] for line in (job.description or "").splitlines() if line.startswith("- ")
    ]
    return f"{job.title}. {job.department or ''}. " + " ".join(lines or [job.description or ""])
