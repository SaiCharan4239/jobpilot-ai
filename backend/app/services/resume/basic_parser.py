"""Rule-based extraction, used when Claude is not configured or not reachable.

It relies on section headings and date ranges. It is much less accurate than Claude on
unusual layouts, and the result is labelled as such for the person to review.
"""

import re
from typing import Any

from app.services.resume.pdf_text import Line
from app.services.resume.sections import BULLET, LABEL, divide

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
_PLACE = re.compile(r"[^\W\d_][\w .'’-]{1,40}(?:,\s*[^\W\d_][\w .'’()-]{1,40}){1,2}")
_GRADE = re.compile(
    r"\b(?:c?gpa|grade|percentage|marks|score)\b\s*[:\-–]?\s*"
    r"\d[\d.]*(?:\s*/\s*\d+(?:\.\d+)?|\s*%)?"
    r"|\b\d{1,2}(?:\.\d+)?\s*(?:%|/\s*(?:10|4)(?:\.0+)?\b)(?:\s*c?gpa)?"
    r"|\b(?:first|second|upper second) class(?: hono?u?rs)?|\bcum laude\b",
    re.I,
)
_STRONG = re.compile(r"\s*(?:\||•|·|\t|\s{3,}|\s[–—-]\s)\s*")
_SPLIT = re.compile(r"\s*(?:\||•|·|–|—|\t|\s-\s|,|\s{3,}|\sat\s)\s*")


def items_of(lines: list[str]) -> list[str]:
    """Join wrapped lines back onto the bullet they belong to."""
    items: list[str] = []
    has_bullets = any(BULLET.match(line) for line in lines)
    for line in lines:
        if BULLET.match(line):
            items.append(BULLET.sub("", line).strip())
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
    dated = [i for i, line in enumerate(lines) if not BULLET.match(line) and date.search(line)]
    starts: list[int] = []
    for i in dated:
        previous = lines[i - 1] if i else ""
        floor = starts[-1] if starts else -1
        # "Company" on its own line directly above "Title   Jan 2020 - Present"
        above = (
            i - 1 > floor
            and i - 1 not in dated
            and not BULLET.match(previous)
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
        below = None
        if start == i and body and not BULLET.match(body[0]) and len(body[0]) < 90:
            # Bullets may be drawn as shapes, which leaves only the job title to go by.
            is_title = _TITLE_WORDS.search(body[0]) and not body[0].endswith(".")
            has_bullets = any(BULLET.match(line) for line in body)
            if len(_parts(rest)) < 2 and (is_title or has_bullets):
                header.append(body[0])
                body = body[1:]
            elif has_bullets and len(_parts(rest)) >= 2 and not body[0].endswith("."):
                below, body = body[0].strip(), body[1:]
        entry = {"parts": [_parts(h) for h in header], "match": match, "body": body}
        entries.append({**entry, "below": below, "line": rest})
    return entries


def _experience(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    for entry in _entries(lines, _RANGE):
        parts = [p for group in entry["parts"] for p in group]
        title = next((p for p in parts if _TITLE_WORDS.search(p)), None)
        others = [p for p in parts if p != title]
        end = entry["match"]["end"]
        below = entry["below"]
        place = below if below and _PLACE.fullmatch(below) else None
        out.append(
            {
                "title": title,
                "company": others[0] if others else None,
                "team": None if place else below,
                "location": ", ".join(others[1:3]) or place,
                "start_date": entry["match"]["start"],
                "end_date": end,
                "is_current": not any(c.isdigit() for c in end),
                "highlights": items_of(entry["body"]),
            }
        )
    return out


def _field_and_school(texts: list[str], degree: str | None, school: str | None) -> tuple:
    """The field of study after the degree, and the school with its city, as written."""
    field = None
    full = school
    for text in texts:
        parts = _parts(text)
        if school in parts and parts[-1] != school:
            place = f"{school}, {parts[parts.index(school) + 1]}"
            if place in text and _PLACE.fullmatch(place) and not place.endswith(f", {degree}"):
                full = place
        if degree in parts and parts[-1] != degree:
            after = parts[parts.index(degree) + 1]
            if not _SCHOOL.search(after) and f"{degree}, {after}" in text:
                field = after
    return field, full


def _education(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    pattern = _RANGE if any(_RANGE.search(line) for line in lines) else _SINGLE
    entries = _entries(lines, pattern)
    if not entries and lines:
        parts = [_parts(line) for line in lines[:3]]
        entries = [{"parts": parts, "match": None, "body": [], "below": None, "line": lines[0]}]
    for entry in entries:
        body = [entry["below"], *entry["body"]] if entry["below"] else entry["body"]
        found = next((m for t in [entry["line"], *body] if (m := _GRADE.search(t))), None)
        grade = found.group().strip() if found else None
        if grade:
            body = [t for line in body if (t := line.replace(grade, "").strip(" ,;|()"))]
        extra = [line for line in body if not BULLET.match(line) and len(line) < 90]
        candidates = [p for group in entry["parts"] for p in group]
        candidates += [p for line in extra[:1] for p in _parts(line)]
        degree = next((p for p in candidates if _DEGREE.search(p)), None)
        school = next((p for p in candidates if _SCHOOL.search(p) and p != degree), None)
        if not degree and not school:
            continue
        match = entry["match"]
        groups = match.groupdict() if match else {}
        texts = [t for line in [entry["line"], *extra[:1]] for t in _STRONG.split(line)]
        field, full_school = _field_and_school(texts, degree, school)
        used = (degree, school, full_school)
        out.append(
            {
                "degree": degree,
                "specialization": field,
                "institution": full_school,
                "grade": grade,
                "start_date": groups.get("start"),
                "end_date": groups.get("end"),
                "achievements": [i for i in items_of(body) if i not in used],
            }
        )
    return out


_SKILL_SPLIT = re.compile(r"[,;|•·]|\s{3,}")


def _skills(lines: list[str]) -> list[dict[str, Any]]:
    """Skills by the label in front of them, such as "Cloud: AWS, Docker"."""
    # A line that ends in the middle of a list goes on in the next one.
    joined: list[str] = []
    for line in lines:
        text = line.strip()
        goes_on = joined and (joined[-1].endswith((",", "&", "/")) or text[:1].islower())
        if goes_on and not BULLET.match(line) and not LABEL.match(text):
            joined[-1] += f" {text}"
        else:
            joined.append(text)
    groups: list[dict[str, Any]] = []
    for line in joined:
        text = BULLET.sub("", line).strip()
        label = LABEL.match(text)
        name = label.group().strip(" :") if label else None
        items = _split(_SKILL_SPLIT, text[label.end() :] if label else text)
        skills = [s for i in items if 0 < len(s := _trim(i).strip(" .")) <= 200]
        if not name and groups and (not groups[-1]["skills"] or not groups[-1]["name"]):
            groups[-1]["skills"] += skills  # the label had a line of its own, or there is none
        else:
            groups.append({"name": name, "skills": skills})
    return [{**g, "skills": list(dict.fromkeys(g["skills"]))} for g in groups if g["skills"]]


def _projects(lines: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    has_bullets = any(BULLET.match(line) for line in lines)
    after_bullet = False
    for line in lines:
        text = BULLET.sub("", line).strip()
        if BULLET.match(line):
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


def _place(top: list[str], name: str | None, headline: str | None) -> str | None:
    """ "City, Country" among the contact details."""
    for line in top[:8]:
        if line.strip() in (name, headline):
            continue
        for part in _STRONG.split(line):
            text = part.strip(" ,")
            if _PLACE.fullmatch(text) and not _TITLE_WORDS.search(text):
                return text
    return None


def parse(text: str, links: list[str], lines: list[Line] | None = None) -> dict[str, Any]:
    if lines is None:
        lines = [Line(line.rstrip()) for line in text.splitlines() if line.strip()]
    above, divided = divide(lines)
    top = [line.text for line in above]
    sections: dict[str, list[str]] = {}
    for section in divided:
        if section.key != "extra":
            sections.setdefault(section.key, []).extend(line.text for line in section.lines)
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
    skills = _skills(sections.get("skills", []))
    languages = _skills(sections.get("languages", []))
    no_email = _EMAIL.sub(" ", text)
    return {
        "full_name": name,
        "headline": headline,
        "email": email.group() if email else None,
        "phone": phone.group().strip() if phone else None,
        "location": _place(top, name, headline),
        "links": [u.rstrip(".);") for u in _URL.findall(no_email)] + links,
        "summary": " ".join(line.strip() for line in sections.get("summary", [])) or None,
        "experience": _experience(sections.get("experience", [])),
        "education": _education(sections.get("education", [])),
        "skills": [s for g in skills for s in g["skills"]],
        "skill_groups": skills if any(g["name"] for g in skills) else [],
        "projects": _projects(sections.get("projects", [])),
        "certifications": [{"name": i} for i in items_of(sections.get("certifications", []))],
        "achievements": items_of(sections.get("achievements", [])),
        "languages": [s for g in languages for s in g["skills"]],
    }
