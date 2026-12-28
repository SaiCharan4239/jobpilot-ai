"""Rule-based extraction, used when Claude is not configured or not reachable.

It relies on section headings and date ranges. It is much less accurate than Claude on
unusual layouts, and the result is labelled as such for the person to review.
"""

import re
from typing import Any

from app.services.resume.pdf_text import BULLETS

SECTIONS = {
    "summary": r"(professional |career |executive )?(summary|profile|objective)|about( me)?",
    "experience": r"(professional |work |relevant |employment )?(experience|history)|employment",
    "education": r"education( and training)?|academic (background|qualifications)|qualifications",
    "skills": r"((technical|core|key|professional) )?(skills|competencies|expertise)"
    r"( (and|&) (tools|technologies|competencies))?|technologies",
    "projects": r"((personal|academic|key|selected|relevant) )?projects",
    "certifications": r"(licen[sc]es (and|&) )?certifications?|certificates"
    r"|courses (and|&) certifications",
    "achievements": r"(key )?(achievements|accomplishments)"
    r"|awards( (and|&) (honou?rs|achievements))?|honou?rs( (and|&) awards)?|publications",
    "languages": r"languages",
    "other": r"references|interests|hobbies|volunteer(ing)?( experience)?|extracurricular.*",
}
_HEADINGS = {name: re.compile(rf"^({pattern})$", re.I) for name, pattern in SECTIONS.items()}
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?,?"
)
_POINT = rf"(?:{_MONTH}\s+(?:19|20)\d\d|\d{{1,2}}/(?:19|20)\d\d|(?:19|20)\d\d)"
_RANGE = re.compile(
    rf"\(?(?P<start>{_POINT})\s*(?:-|–|—|to|until)\s*"
    rf"(?P<end>{_POINT}|present|current|now|ongoing|today)\)?",
    re.I,
)
_SINGLE = re.compile(rf"\(?(?P<end>{_POINT})\)?", re.I)
_BULLET = re.compile(rf"^\s*(?:[{re.escape(BULLETS)}\uf0b7]|o(?=\s+[A-Z]))\s+")
_LABEL = re.compile(r"^[A-Z][^:,;|]{1,58}:(?:\s+|$)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?\(?\d[\d\s().-]{7,17}\d")
_URL = re.compile(
    r"(?:https?://|www\.)[^\s|,<>]+|(?:linkedin\.com|github\.com|gitlab\.com)/[^\s|,<>]+", re.I
)
_TITLE_WORDS = re.compile(
    r"\b(engineer|developer|manager|analyst|scientist|intern|consultant|designer|architect|"
    r"nurse|teacher|lecturer|professor|assistant|associate|director|lead|head|officer|"
    r"specialist|coordinator|administrator|accountant|technician|executive|representative|"
    r"supervisor|researcher|writer|editor|chef|driver|clerk|trainee|founder|president|"
    r"physician|pharmacist|therapist|programmer|tester|recruiter|advisor|planner|buyer)\b",
    re.I,
)
_DEGREE = re.compile(
    r"\b(bachelor|master|doctor|ph\.?\s?d|b\.?\s?tech|m\.?\s?tech|b\.?\s?sc|m\.?\s?sc|b\.?\s?a|"
    r"m\.?\s?a|b\.?\s?e|b\.?\s?eng|m\.?\s?eng|mba|b\.?\s?com|m\.?\s?com|diploma|associate|"
    r"high school|certificate|a-levels?|ll\.?b|ll\.?m|mbbs)\b",
    re.I,
)
_SCHOOL = re.compile(
    r"\b(university|college|institute|school|academy|universit\w+|polytechnic|iit|nit)\b", re.I
)
_SPLIT = re.compile(r"\s*(?:\||•|·|–|—|\t|\s-\s|,|\s{3,}|\sat\s)\s*")


def _heading(line: str) -> str | None:
    text = re.sub(r"[^A-Za-z&\s]", "", line).strip()
    if not text or len(text) > 45 or _BULLET.match(line):
        return None
    for name, pattern in _HEADINGS.items():
        if pattern.match(text):
            return name
    return None


def _sections(lines: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"top": []}
    current = "top"
    for line in lines:
        if name := _heading(line):
            current = name
            out.setdefault(current, [])
        else:
            out[current].append(line)
    return out


def _items(lines: list[str]) -> list[str]:
    """Join wrapped lines back onto the bullet they belong to."""
    items: list[str] = []
    has_bullets = any(_BULLET.match(line) for line in lines)
    for line in lines:
        if _BULLET.match(line):
            items.append(_BULLET.sub("", line).strip())
        elif has_bullets and items:
            items[-1] += f" {line.strip()}"
        else:
            items.append(line.strip())
    return [i for i in items if i]


def _parts(line: str) -> list[str]:
    return [part for p in _split(_SPLIT, line) if (part := _trim(p))]


def _split(pattern: re.Pattern[str], text: str) -> list[str]:
    """Split, but never inside brackets: "Engineer (Platform, Payments)" is one title."""
    out, start = [], 0
    for found in pattern.finditer(text):
        before = text[: found.start()]
        inside = before.count("(") > before.count(")") and ")" in text[found.end() :]
        if not inside:
            out.append(text[start : found.start()])
            start = found.end()
    return [*out, text[start:]]


def _trim(text: str) -> str:
    """Remove separators, and brackets that are around the whole text or lack a partner."""
    text = text.strip(" ,;")
    if text.startswith("(") and text.find(")") in (-1, len(text) - 1):
        text = text[1:].removesuffix(")")
    if text.count(")") > text.count("(") and text.endswith(")"):
        text = text[:-1]
    if text.count("(") > text.count(")") and text.endswith("("):
        text = text[:-1]
    return text.strip(" ,;")


def _entries(lines: list[str], date: re.Pattern[str]) -> list[dict[str, Any]]:
    """Split a section into dated entries: header lines around the date, then the body."""
    dated = [i for i, line in enumerate(lines) if not _BULLET.match(line) and date.search(line)]
    starts: list[int] = []
    for i in dated:
        previous = lines[i - 1] if i else ""
        floor = starts[-1] if starts else -1
        # "Company" on its own line directly above "Title   Jan 2020 - Present"
        above = (
            i - 1 > floor
            and i - 1 not in dated
            and not _BULLET.match(previous)
            and not previous[:1].islower()  # the end of a wrapped bullet point
            and len(previous) < 90
            and not previous.rstrip().endswith((".", ";"))
        )
        starts.append(i - 1 if above else i)
    entries = []
    for n, (start, i) in enumerate(zip(starts, dated, strict=True)):
        stop = starts[n + 1] if n + 1 < len(starts) else len(lines)
        match = date.search(lines[i])
        assert match
        header = [lines[start]] if start != i else []
        rest = f"{lines[i][: match.start()]} | {lines[i][match.end() :]}"
        header.append(rest)
        body = lines[i + 1 : stop]
        if start == i and body and not _BULLET.match(body[0]) and len(body[0]) < 90:
            # Bullets may be drawn as shapes, which leaves only the job title to go by.
            is_title = _TITLE_WORDS.search(body[0]) and not body[0].endswith(".")
            has_bullets = any(_BULLET.match(line) for line in body)
            if len(_parts(rest)) < 2 and (is_title or has_bullets):
                header.append(body[0])
                body = body[1:]
        entries.append({"parts": [_parts(h) for h in header], "match": match, "body": body})
    return entries


def _experience(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    for entry in _entries(lines, _RANGE):
        parts = [p for group in entry["parts"] for p in group]
        title = next((p for p in parts if _TITLE_WORDS.search(p)), None)
        others = [p for p in parts if p != title]
        end = entry["match"]["end"]
        out.append(
            {
                "title": title,
                "company": others[0] if others else None,
                "location": ", ".join(others[1:3]) or None,
                "start_date": entry["match"]["start"],
                "end_date": end,
                "is_current": not any(c.isdigit() for c in end),
                "highlights": _items(entry["body"]),
            }
        )
    return out


def _education(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    pattern = _RANGE if any(_RANGE.search(line) for line in lines) else _SINGLE
    entries = _entries(lines, pattern)
    if not entries and lines:
        entries = [{"parts": [_parts(line) for line in lines[:3]], "match": None, "body": []}]
    for entry in entries:
        extra = [line for line in entry["body"] if not _BULLET.match(line) and len(line) < 90]
        candidates = [p for group in entry["parts"] for p in group]
        candidates += [p for line in extra[:1] for p in _parts(line)]
        degree = next((p for p in candidates if _DEGREE.search(p)), None)
        school = next((p for p in candidates if _SCHOOL.search(p) and p != degree), None)
        if not degree and not school:
            continue
        match = entry["match"]
        groups = match.groupdict() if match else {}
        out.append(
            {
                "degree": degree,
                "institution": school,
                "start_date": groups.get("start"),
                "end_date": groups.get("end"),
                "achievements": [i for i in _items(entry["body"]) if i not in (degree, school)],
            }
        )
    return out


_SKILL_SPLIT = re.compile(r"[,;|•·]|\s{3,}")


def _skills(lines: list[str]) -> list[str]:
    # A line that ends in the middle of a list goes on in the next one.
    joined: list[str] = []
    for line in lines:
        text = line.strip()
        goes_on = joined and (joined[-1].endswith((",", "&", "/")) or text[:1].islower())
        if goes_on and not _BULLET.match(line) and not _LABEL.match(text):
            joined[-1] += f" {text}"
        else:
            joined.append(text)
    out: list[str] = []
    for line in joined:
        text = _LABEL.sub("", _BULLET.sub("", line)).strip()
        for item in _split(_SKILL_SPLIT, text):
            group = re.fullmatch(r"([^()]+)\(([^()]+)\)", item.strip())
            if group and len(item) > 60:  # a long list in brackets: each of them is a skill
                out += [group.group(1), *_SKILL_SPLIT.split(group.group(2))]
            else:
                out.append(item)
    skills = (_trim(s).strip(" .") for s in out)
    return [s for s in dict.fromkeys(skills) if 0 < len(s) <= 100]


def _projects(lines: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    has_bullets = any(_BULLET.match(line) for line in lines)
    after_bullet = False
    for line in lines:
        text = _BULLET.sub("", line).strip()
        if _BULLET.match(line):
            starts_new, after_bullet = False, True
        elif has_bullets:
            starts_new = not (after_bullet and text[:1].islower())
            after_bullet = after_bullet and not starts_new
        else:
            starts_new = len(text) < 80
        if starts_new or not out:
            name, _, description = text.partition(": ")
            out.append({"name": name, "description": description, "technologies": []})
        else:
            out[-1]["description"] = f"{out[-1]['description']} {text}".strip()
    return out


def parse(text: str, links: list[str]) -> dict[str, Any]:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    sections = _sections(lines)
    top = sections["top"]
    head = "\n".join(top[:12])
    email = _EMAIL.search(text)
    phone = _PHONE.search(_URL.sub(" ", head))
    name = next(
        (
            line.strip()
            for line in top[:3]
            if 2 <= len(line.split()) <= 5
            and not re.search(r"[\d@:/|]", line)
            and not _TITLE_WORDS.search(line)
        ),
        None,
    )
    headline = next(
        (
            line.strip()
            for line in top[:4]
            if line.strip() != name
            and _TITLE_WORDS.search(line)
            and len(line) < 100
            and "@" not in line
        ),
        None,
    )
    no_email = _EMAIL.sub(" ", text)
    return {
        "full_name": name,
        "headline": headline,
        "email": email.group() if email else None,
        "phone": phone.group().strip() if phone else None,
        "links": [u.rstrip(".);") for u in _URL.findall(no_email)] + links,
        "summary": " ".join(line.strip() for line in sections.get("summary", [])) or None,
        "experience": _experience(sections.get("experience", [])),
        "education": _education(sections.get("education", [])),
        "skills": _skills(sections.get("skills", [])),
        "projects": _projects(sections.get("projects", [])),
        "certifications": [{"name": i} for i in _items(sections.get("certifications", []))],
        "achievements": _items(sections.get("achievements", [])),
        "languages": _skills(sections.get("languages", [])),
    }
