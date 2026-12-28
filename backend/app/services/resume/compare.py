"""Take over a new reading of a resume without losing what the person typed in.

A value that an earlier reading of a file had put there may be replaced. Anything else is the
person's own, and stays unless they decide otherwise.
"""

import copy
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.schemas.resume import ResumeContent, SkillGroup

Document = dict[str, Any]

PERSONAL = {
    "full_name": "Full name",
    "headline": "Headline",
    "email": "Email",
    "phone": "Phone",
    "location": "Location",
    "linkedin_url": "LinkedIn",
    "github_url": "GitHub",
    "portfolio_url": "Portfolio",
    "links": "Links",
    "summary": "Summary",
}
# For each list of entries: what identifies an entry, and all its other fields.
ENTRIES: dict[str, tuple[tuple[str, ...], dict[str, str]]] = {
    "experience": (
        ("company", "title", "start_date"),
        {
            "title": "Job title",
            "company": "Employer",
            "team": "Team or client",
            "location": "Location",
            "start_date": "Start",
            "end_date": "End",
            "is_current": "Works there now",
            "highlights": "Responsibilities and achievements",
        },
    ),
    "education": (
        ("institution", "degree", "end_date"),
        {
            "degree": "Degree",
            "specialization": "Field of study",
            "institution": "School",
            "start_date": "Start",
            "end_date": "End",
            "grade": "Grade",
            "achievements": "Details",
        },
    ),
    "projects": (
        ("name",),
        {"description": "Description", "technologies": "Technologies", "url": "Link"},
    ),
    "certifications": (("name",), {"issuer": "Issuer", "date": "Date"}),
}
_LISTS = {"skills": "Skills", "achievements": "Achievements"}


@dataclass
class Difference:
    id: str
    section: str
    label: str
    before: list[str]
    after: list[str]
    value: Any
    yours: bool = False  # the present value was typed in
    suggested: bool = True
    kept: list[str] = field(default_factory=list)  # the person's own items in `after`


def document_of(content: ResumeContent) -> Document:
    data = content.model_dump(mode="json")
    personal = ("full_name", "headline", "email", "phone", "location", "links", "summary")
    return {
        "personal": {key: data[key] for key in personal},
        **{key: data[key] for key in (*ENTRIES, *_LISTS)},
    }


def _squash(value: Any) -> str:
    return "".join(ch for ch in str(value or "").casefold() if ch.isalnum() or ch in "+#")


def _same_entry(a: Document, b: Document, keys: tuple[str, ...]) -> int:
    """How sure it is that two entries are about the same job, degree or project."""
    score = 0
    for key in keys:
        x, y = _squash(a.get(key)), _squash(b.get(key))
        if x and y:
            score += 2 if x == y else 1 if min(len(x), len(y)) > 3 and (x in y or y in x) else 0
    return score if score >= min(2, 2 * len(keys)) else 0


def _match(entry: Document, among: list[Document], keys: tuple[str, ...]) -> int | None:
    scores = [_same_entry(entry, other, keys) for other in among]
    return scores.index(max(scores)) if scores and max(scores) else None


def _merge(mine: list[str], new: list[str], readings: Iterable[list[str]]) -> tuple[list, list]:
    """The new list with the person's additions, without what they removed. Also the additions."""
    have = {_squash(x) for x in mine}
    base = max(
        ({_squash(x) for x in r} for r in readings), key=lambda r: len(r & have), default=set()
    )
    if not base & have:
        base = set()
    listed = {_squash(x) for x in new}
    everything = "\n".join(map(_squash, new))

    def covered(text: str) -> bool:
        """Read now as well, or a part of a sentence that is read as a whole now."""
        return text in listed or (len(text) >= 25 and text in everything)

    own = [x for x in mine if _squash(x) not in base and not covered(_squash(x))]
    removed = base - have
    return [x for x in new if _squash(x) not in removed] + own, own


def _shown(value: Any) -> list[str]:
    if isinstance(value, bool):
        return ["Yes" if value else "No"]
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)] if value else []


def _field(
    id: str, section: str, label: str, mine: Any, new: Any, readings: list[Any]
) -> Difference | None:
    if isinstance(mine, list) or isinstance(new, list):
        merged, own = _merge(mine or [], new or [], [r or [] for r in readings])
        if merged == (mine or []):
            return None
        return Difference(id, section, label, _shown(mine), _shown(merged), merged, kept=own)
    if new in (None, "") or new == mine:  # an empty field never erases anything
        return None
    yours = mine not in (None, "", False) and mine not in readings
    return Difference(id, section, label, _shown(mine), _shown(new), new, yours, not yours)


def _name(entry: Document) -> str:
    parts = [entry.get(k) for k in ("title", "company", "degree", "institution", "name")]
    return ", ".join(p for p in parts if p) or "Entry"


def _summary(entry: Document) -> list[str]:
    dates = " – ".join(d for d in (entry.get("start_date"), entry.get("end_date")) if d)
    return [text for text in (_name(entry), dates) if text]


def compare(mine: Document, new: Document, readings: list[Document]) -> list[Difference]:
    out: list[Difference | None] = []
    for key, value in new["personal"].items():
        if key in mine["personal"]:
            earlier = [r["personal"].get(key) for r in readings]
            present = mine["personal"][key]
            label = PERSONAL[key]
            out.append(_field(f"personal.{key}", "personal", label, present, value, earlier))
    for section, (keys, fields) in ENTRIES.items():
        taken: set[int] = set()
        for n, entry in enumerate(new[section]):
            free = [e if i not in taken else {} for i, e in enumerate(mine[section])]
            i = _match(entry, free, keys)
            if i is None:
                found = _summary(entry)
                name = _name(entry)
                out.append(Difference(f"{section}.new.{n}", section, name, [], found, entry))
                continue
            taken.add(i)
            present = mine[section][i]
            earlier = [
                r[section][j]
                for r in readings
                if (j := _match(present, r[section], keys)) is not None
            ]
            place_name = entry.get("company") or entry.get("institution") or _name(entry)
            for key, label in fields.items():
                values = [e.get(key) for e in earlier]
                label = f"{label}, {place_name}"
                place = f"{section}.{i}.{key}"
                out.append(_field(place, section, label, present.get(key), entry.get(key), values))
        for i, entry in enumerate(mine[section]):
            read = any(_match(entry, r[section], keys) is not None for r in readings)
            if new[section] and i not in taken and read:
                gone = Difference(f"{section}.gone.{i}", section, _name(entry), [], [], None)
                gone.before, gone.suggested = _summary(entry), False
                out.append(gone)
    for section, label in _LISTS.items():
        if new[section]:
            earlier = [r[section] for r in readings]
            out.append(_field(section, section, label, mine[section], new[section], earlier))
    return [d for d in out if d]


def take_over(mine: Document, chosen: list[Difference]) -> Document:
    out = copy.deepcopy(mine)
    gone: dict[str, set[int]] = {}
    for d in chosen:
        match d.id.split("."):
            case ["personal", key]:
                out["personal"][key] = d.value
            case [section, "new", _]:
                out[section].append(d.value)
            case [section, "gone", index]:
                gone.setdefault(section, set()).add(int(index))
            case [section, index, key]:
                out[section][int(index)][key] = d.value
            case [section]:
                out[section] = d.value
    for section, indexes in gone.items():
        out[section] = [e for i, e in enumerate(out[section]) if i not in indexes]
    return out


def carry_over(
    edited: ResumeContent, reading: ResumeContent, earlier: list[ResumeContent]
) -> tuple[ResumeContent, list[str]]:
    """A new reading of the same file, with the person's own edits, and notes about them."""
    differences = compare(
        document_of(edited), document_of(reading), list(map(document_of, earlier))
    )
    chosen = [d for d in differences if not d.yours]
    for d in chosen:
        d.suggested = True
    merged = take_over(document_of(edited), chosen)
    personal = merged.pop("personal")
    skills = merged.pop("skills")
    content = reading.model_copy(update={**personal, **merged, "skills": skills}, deep=True)
    if content.skill_groups:
        wanted = {_squash(s) for s in skills}
        for group in content.skill_groups:
            group.skills = [s for s in group.skills if _squash(s) in wanted]
        grouped = {_squash(s) for g in content.skill_groups for s in g.skills}
        if own := [s for s in skills if _squash(s) not in grouped]:
            content.skill_groups.append(SkillGroup(skills=own))
    notes = [
        f"Kept what you typed for {d.label}: {'; '.join(d.before)[:150]}. "
        f"The file says: {'; '.join(d.after)[:150]}"
        for d in differences
        if d.yours
    ]
    notes += [
        f"Kept what you added to {d.label}: {', '.join(d.kept)[:200]}" for d in chosen if d.kept
    ]
    return ResumeContent.model_validate(content.model_dump(warnings=False)), notes
