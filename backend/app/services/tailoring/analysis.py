"""Compare a resume with a job, and check how well software can read the resume."""

import re

from app.schemas.resume import ResumeContent
from app.schemas.tailoring import FormatNote, Keywords
from app.services.matching.analyze import Requirements
from app.services.matching.skills import canonical, find_skills, mentions

# A number that says how much or how many, not a year or a version.
_RESULT = re.compile(
    r"\d[\d.,]*\s*(?:%|percent|x\b|k\b|m\b|bn\b|million|billion|thousand|hours?|days?|weeks?|"
    r"minutes?|seconds?|ms\b|users?|customers?|clients?|people|requests?|teams?|countries)"
    r"|[$€£₹]\s*\d|\b(?:doubled|tripled|halved)\b",
    re.I,
)


def text_of(content: ResumeContent) -> str:
    """All statements in a resume, without name and contact details."""
    lines = [content.headline, content.summary, ", ".join(content.skills)]
    for job in content.experience:
        lines += [job.title, job.company, job.team, *job.highlights]
    for project in content.projects:
        lines += [project.name, project.description, ", ".join(project.technologies)]
    for school in content.education:
        lines += [school.degree, school.specialization, school.institution, *school.achievements]
    lines += [c.name for c in content.certifications]
    lines += [*content.achievements, *content.languages]
    for extra in content.extra_sections:
        lines += [extra.title, *extra.items]
    lines += [group.name for group in content.skill_groups]
    return "\n".join(line for line in lines if line)


def compare_keywords(
    content: ResumeContent, need: Requirements, profile_skills: list[str]
) -> Keywords:
    wanted = list(dict.fromkeys(map(canonical, [*need.required_skills, *need.preferred_skills])))
    present = {s.casefold() for s in mentions(text_of(content), wanted)}
    present |= {canonical(s).casefold() for s in content.skills}
    profile = {canonical(s).casefold() for s in profile_skills}
    absent = [s for s in wanted if s.casefold() not in present]
    return Keywords(
        in_resume=[s for s in wanted if s.casefold() in present],
        only_in_profile=[s for s in absent if s.casefold() in profile],
        missing=[s for s in absent if s.casefold() not in profile],
    )


def has_result(text: str) -> bool:
    return bool(_RESULT.search(text))


def relevance(text: str, need: Requirements) -> int:
    """How much of what the job asks for occurs in a text. Required skills count double."""
    return 2 * len(mentions(text, need.required_skills)) + len(
        mentions(text, need.preferred_skills)
    )


def shown_skills(content: ResumeContent) -> list[str]:
    """Skills that the experience and the projects show, whether or not they are listed."""
    lines = [h for job in content.experience for h in job.highlights]
    for project in content.projects:
        lines += [project.description or "", ", ".join(project.technologies)]
    return find_skills("\n".join(lines))


def format_notes(content: ResumeContent) -> list[FormatNote]:
    notes: list[FormatNote] = []

    def note(level, text: str) -> None:
        notes.append(FormatNote(level=level, text=text))

    if not content.full_name:
        note("problem", "Your name is missing.")
    if missing := [
        n for n, v in (("email", content.email), ("phone number", content.phone)) if not v
    ]:
        note("problem", f"No {' or '.join(missing)}, so employers cannot reach you.")
    if not content.experience and not content.projects:
        note("problem", "There is no experience or project section.")
    if not content.skills:
        note("problem", "There is no skills section. Many systems search it for keywords.")
    undated = [j for j in content.experience if not (j.start_date and (j.end_date or j.is_current))]
    if undated:
        names = ", ".join(j.company or j.title or "a job" for j in undated[:3])
        note("problem", f"Start or end date missing: {names}.")
    if untitled := [j.company or "a job" for j in content.experience if not j.title]:
        note("problem", f"Job title missing: {', '.join(untitled[:3])}.")
    if not content.summary:
        note("advice", "There is no summary. Two or three sentences help a reader place you.")
    if empty := [j.company or j.title or "a job" for j in content.experience if not j.highlights]:
        note("advice", f"No details about what you did: {', '.join(empty[:3])}.")
    points = [h for j in content.experience for h in j.highlights]
    if long := sum(len(p.split()) > 40 for p in points):
        note("advice", f"{long} {'point is' if long == 1 else 'points are'} longer than 40 words.")
    if any(re.match(r"(?:I|My|We)\b", p) for p in points):
        note("advice", 'Points usually start with a verb instead of "I" or "We".')
    if (count := len(text_of(content).split())) > 1100:
        note("advice", f"About {count} words. More than two pages are rarely read in full.")
    return notes
