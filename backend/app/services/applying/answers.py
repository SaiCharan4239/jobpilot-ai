"""Find answers in what the user has stated: the profile, the preferences and the answer bank.

Nothing is guessed. What is not known stays empty. What is likely but not certain is marked, and
is never sent before the user has looked at it.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import date

import pycountry
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SavedAnswer
from app.schemas.applying import Answer, FormField, Value
from app.schemas.profile import Personal, Preferences, ProfileDocument
from app.services.applying.questions import (
    FROM_PROFILE,
    PER_COUNTRY,
    PERMISSION,
    countries_in,
    depends_on_job,
    normal,
    similarity,
    topic_of,
)

SIMILAR = 0.7
_NEGATIVE = re.compile(r"\b(not|no|without|unable|never|except)\b", re.I)


@dataclass
class Known:
    """What the user has stated, and where the job is."""

    email: str
    profile: ProfileDocument
    preferences: Preferences
    job_countries: list[str]
    saved: list[SavedAnswer] = field(default_factory=list)
    used: list[SavedAnswer] = field(default_factory=list)


def country_name(code: str | None) -> str | None:
    found = pycountry.countries.get(alpha_2=code) if code else None
    return (getattr(found, "common_name", None) or found.name) if found else None


def _names(p: Personal) -> tuple[str | None, str | None]:
    """First and last name, only where the split is beyond doubt."""
    parts = (p.full_name or "").split()
    first, last = parts if len(parts) == 2 else (None, None)
    if p.first_name or p.last_name:  # one of them alone does not say which word is the other
        return p.first_name, p.last_name
    return first, last


def _likely_name(topic: str, p: Personal) -> str | None:
    """A guess for longer names, for the user to look at. After that it is in the profile."""
    parts = (p.full_name or "").split()
    known = (p.last_name if topic == "first_name" else p.first_name) or ""
    rest = [w for w in parts if w.casefold() not in known.casefold().split()]
    if known:
        return " ".join(rest) or None
    if len(parts) < 3:
        return None
    return " ".join(parts[:-1]) if topic == "first_name" else parts[-1]


def key_of(topic: str | None, question: str, countries: list[str]) -> str:
    about = (
        f"topic:{topic}" if topic not in (None, "permission") else f"question:{normal(question)}"
    )
    return hashlib.sha256(f"{about}|{','.join(sorted(countries))}".encode()).hexdigest()


def scope_of(f: FormField, known: Known) -> list[str] | None:
    """The countries an answer holds for: none for most questions. None: it cannot be told."""
    named = countries_in(f"{f.label} {f.help or ''}")
    if f.topic not in PER_COUNTRY:
        return sorted(named)
    if named:
        return sorted(named)
    if re.search(r"your current (location|country)", f.label, re.I):
        home = known.profile.work_authorization.country_of_residence
        return [home] if home else None
    return known.job_countries if len(known.job_countries) == 1 else None


def _yes_no(f: FormField, yes: bool) -> Value:
    if f.kind in ("text", "textarea"):
        return "Yes" if yes else "No"
    word = "yes" if yes else "no"
    hits = [o for o in f.options if normal(o).split()[:1] == [word]]
    if len(hits) != 1:
        return None
    return [hits[0]] if f.kind == "multi" else hits[0]


def fits(f: FormField, value: Value) -> Value:
    """The value as this field takes it, or None if it does not fit."""
    if value in (None, "", []):
        return None
    if f.kind in ("select", "multi"):
        by_text = {normal(o): o for o in f.options}
        items = value if isinstance(value, list) else [str(value)]
        hits = [by_text.get(normal(str(i))) for i in items]
        if f.topic == "country" and hits == [None]:
            wanted = str(items[0])
            hits = [
                o for o in f.options if normal(re.sub(r"\(.*?\)|\+\d+", "", o)) == normal(wanted)
            ]
        if hits == [None] and normal(str(items[0])) in ("yes", "no"):
            # "Yes, I am": the only choice that starts with it.
            return _yes_no(f, normal(str(items[0])) == "yes")
        if None in hits or not hits:
            return None
        if f.kind == "multi":
            return [h for h in hits if h]
        return hits[0] if len(hits) == 1 else None
    if isinstance(value, list):
        value = ", ".join(value)
    if isinstance(value, bool):
        return None
    if f.kind == "number":
        numbers = re.findall(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
        return numbers[0] if len(numbers) == 1 else None
    if f.kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            return None
    if f.max_length and len(str(value)) > f.max_length:
        return None
    return str(value)


def _twisted(label: str) -> bool:
    """A question about permission that is asked the other way round."""
    return bool(_NEGATIVE.search(re.sub(r"\bwithout\b", "", label, flags=re.I)))


def _work_permission(f: FormField, known: Known) -> Answer | None:
    w = known.profile.work_authorization
    where = scope_of(f, known)
    if not where or len(where) != 1:
        return None
    allowed = where[0] in w.authorized_countries
    needs = w.requires_sponsorship
    place = country_name(where[0])
    result: bool | None = None
    if f.topic == "permission" or _twisted(f.label):
        return None
    if f.topic == "authorization":
        result = True if allowed else None
    elif f.topic == "without_sponsorship":
        result = True if allowed and needs == "no" else None
        if not allowed and needs == "yes":
            result = False
    elif allowed:
        result = False if needs == "no" else None
    elif needs == "yes":
        result = True
    if result is None:
        return None
    note = (
        f"Your profile says that you may work in {place}."
        if allowed
        else f"Your profile says that you need sponsorship, and does not list {place}."
    )
    value = _yes_no(f, result)
    return Answer(value=value, source="profile", note=note) if value else None


def _from_profile(f: FormField, known: Known) -> tuple[Value, str] | None:
    p, prefs = known.profile.personal, known.preferences
    first, last = _names(p)
    current = next((e for e in known.profile.experience if e.is_current), None)
    home = country_name(known.profile.work_authorization.country_of_residence)
    facts: dict[str, Value] = {
        "first_name": first,
        "last_name": last,
        "full_name": p.full_name,
        "email": known.email,
        "phone": p.phone,
        "linkedin": p.linkedin_url,
        "github": p.github_url,
        "portfolio": p.portfolio_url,
        "location": p.location,
        "country": home,
        "current_company": current.company if current else None,
        "current_title": current.title if current else None,
    }
    if value := facts.get(f.topic or ""):
        return value, "profile"
    if f.topic == "years_experience" and p.total_experience_years is not None:
        return f"{p.total_experience_years:g}", "profile"
    if (
        f.topic == "relocation"
        and prefs.open_to_relocation is not None
        and not countries_in(f.label)
    ):
        return _yes_no(f, prefs.open_to_relocation), "preferences"
    return None


def _value(row: SavedAnswer) -> Value:
    return row.value.get("value")


def _from_bank(f: FormField, known: Known) -> Answer | None:
    where = scope_of(f, known)
    by_key = {row.key: row for row in known.saved}
    if where is not None:
        for topic in dict.fromkeys((f.topic, None)):
            row = by_key.get(key_of(topic, f.label, where))
            if row and normal(row.question) != normal(f.label):
                if topic and topic_of(row.question) != topic:
                    continue  # kept by an earlier version, which understood it differently
                if topic in PERMISSION and (_twisted(f.label) or _twisted(row.question)):
                    continue
            value = fits(f, _value(row)) if row else None
            if row and value is not None:
                known.used.append(row)
                if depends_on_job(f):
                    note = "You saved this answer before. Check that it is right for this job."
                    return Answer(value=value, source="bank", check=True, note=note)
                return Answer(value=value, source="bank")
    # The same question in other words. It is only a suggestion, as one word can change a meaning.
    ranked = sorted(
        ((similarity(f.label, row.question), str(row.id), row) for row in known.saved),
        key=lambda item: (-item[0], item[1]),
    )
    for score, _, row in ranked[:3]:
        saved_for = set(filter(None, row.countries.split(",")))
        if score < SIMILAR or (saved_for and saved_for != set(where or [])):
            continue
        if bool(_NEGATIVE.search(f.label)) != bool(_NEGATIVE.search(row.question)):
            continue
        value = fits(f, _value(row))
        if value is not None:
            known.used.append(row)
            note = f"You answered a similar question before: “{row.question[:200]}”"
            return Answer(value=value, source="bank", check=True, note=note)
    return None


def find(f: FormField, known: Known) -> Answer:
    """The answer to one question, or an empty one."""
    if f.personal_choice or f.kind == "file":
        return Answer()
    if f.topic in PERMISSION:
        # What the user stated for this country wins over what follows from the profile.
        return _from_bank(f, known) or _work_permission(f, known) or Answer()
    if stated := _from_profile(f, known):
        value, source = stated
        fitted = fits(f, value)
        if fitted is not None:
            return Answer(value=fitted, source=source)  # type: ignore[arg-type]
    if f.topic in ("first_name", "last_name"):
        likely = fits(f, _likely_name(f.topic, known.profile.personal))
        if likely is not None:
            note = "Check how your name is split. You are asked only once."
            return Answer(value=likely, source="profile", check=True, note=note)
    return _from_bank(f, known) or Answer()


def can_save(f: FormField) -> bool:
    """Whether the answer can be used for other jobs."""
    return (
        not f.personal_choice
        and f.kind not in ("file", "checkbox")
        and f.topic not in FROM_PROFILE
        and not depends_on_job(f)
    )


def name_part(f: FormField, value: Value) -> dict[str, str]:
    """What the answer says about first or last name, for the profile."""
    if f.topic not in ("first_name", "last_name") or not isinstance(value, str):
        return {}
    if not value.strip() or len(value) > 200 or re.search(r"\bpreferred\b", f.label, re.I):
        return {}
    return {f.topic: value.strip()}


def save(db: Session, user_id: uuid.UUID, f: FormField, value: Value, known: Known) -> None:
    """Keep an answer for the next application. Does not commit."""
    where = scope_of(f, known)
    if not can_save(f) or where is None or value in (None, "", []):
        return
    store(db, user_id, f.topic, f.label, where, value)


def store(
    db: Session,
    user_id: uuid.UUID,
    topic: str | None,
    question: str,
    countries: list[str],
    value: Value,
) -> SavedAnswer:
    key = key_of(topic, question, countries)
    row = db.scalar(
        select(SavedAnswer)
        .where(SavedAnswer.user_id == user_id, SavedAnswer.key == key)
        .with_for_update()
    )
    if row is None:
        row = SavedAnswer(id=uuid.uuid4(), user_id=user_id, key=key)
        db.add(row)
    row.topic, row.question = topic, question[:500]
    row.countries, row.value = ",".join(sorted(countries))[:100], {"value": value}
    db.flush()
    return row


def problem(f: FormField, value: Value) -> str | None:
    """Why an answer of the user cannot be entered in this field."""
    if value in (None, "", []):
        return None
    if f.kind == "checkbox":
        return None if isinstance(value, bool) else "Tick the box or leave it empty."
    if isinstance(value, bool):
        return "Give an answer."
    if f.kind == "multi":
        items = value if isinstance(value, list) else [value]
        return None if set(items) <= set(f.options) or not f.options else "Choose from the list."
    if isinstance(value, list):
        return "Give one answer."
    if f.kind == "select" and value not in f.options:
        return "Choose from the list."
    if f.max_length and len(value) > f.max_length:
        return f"The website takes up to {f.max_length} characters."
    if f.kind == "number" and not re.fullmatch(r"-?\d+(\.\d+)?", value):
        return "Enter a number."
    if f.kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        return "Enter an email address."
    if f.kind == "date":
        try:
            date.fromisoformat(value)
        except ValueError:
            return "Enter a date."
    if f.kind == "url" and not re.match(r"https?://\S+\.\S+$", value):
        return "Enter a full web address, starting with https://"
    return None
