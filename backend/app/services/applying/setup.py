"""The answers that most forms ask for, collected on one page.

Each goes to where it belongs: the profile, the preferences or the answer bank. So there is one
place for each fact, and this page only shows them together.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SavedAnswer, User
from app.schemas.applying import ApplySetup, ApplySetupOut, CountrySetup, Permission
from app.schemas.profile import ProfileUpdate
from app.services import profile as profiles
from app.services.applying.answers import _names, country_name, key_of, store

GENERAL = {
    "notice_period": "What is your notice period?",
    "start_date": "What is your earliest start date?",
    "how_heard": "How did you hear about this job?",
}
SALARY = "What are your salary expectations in {}?"
PERMISSIONS = {
    "authorization": ("Are you authorized to work in {}?", {"free": "Yes", "sponsor": "No"}),
    "sponsorship": ("Do you require sponsorship to work in {}?", {"free": "No", "sponsor": "Yes"}),
    "without_sponsorship": (
        "Can you work in {} without sponsorship?",
        {"free": "Yes", "sponsor": "No"},
    ),
}
PERSONAL = ("first_name", "last_name", "phone", "location", "linkedin_url")


def _rows(db: Session, user_id: uuid.UUID) -> dict[str, SavedAnswer]:
    rows = db.scalars(select(SavedAnswer).where(SavedAnswer.user_id == user_id))
    return {row.key: row for row in rows}


def _text(row: SavedAnswer | None) -> str | None:
    value = row.value.get("value") if row else None
    text = ", ".join(value) if isinstance(value, list) else value
    return text[:200] if isinstance(text, str) else None


def read(db: Session, user: User) -> ApplySetupOut:
    now = profiles.get_profile(db, user.id)
    personal, work = now.profile.personal, now.profile.work_authorization
    rows = _rows(db, user.id)

    def permission(code: str) -> Permission | None:
        said = {topic: _text(rows.get(key_of(topic, "", [code]))) for topic in PERMISSIONS}
        for choice in ("free", "sponsor"):
            if all(said[topic] == values[choice] for topic, (_, values) in PERMISSIONS.items()):
                return choice  # type: ignore[return-value]
        if any(said.values()):
            return None  # they answered differently on a form, so they should look at it
        if code in work.authorized_countries:
            return "free" if work.requires_sponsorship == "no" else None
        return "sponsor" if work.requires_sponsorship == "yes" else None

    first, last = _names(personal)
    out = ApplySetupOut(
        first_name=first,
        last_name=last,
        phone=personal.phone,
        location=personal.location,
        linkedin_url=personal.linkedin_url,
        country_of_residence=work.country_of_residence,
        relocation=now.preferences.open_to_relocation,
        **{topic: _text(rows.get(key_of(topic, "", []))) for topic in GENERAL},
        countries=[
            CountrySetup(
                country=code,
                permission=permission(code),
                salary=_text(rows.get(key_of("salary", "", [code]))),
            )
            for code in now.preferences.target_countries
        ],
        missing=0,
    )
    values = out.model_dump(exclude={"missing", "countries", "linkedin_url"}).values()
    out.missing = sum(v is None for v in values) + sum(
        (c.permission is None) + (c.salary is None) for c in out.countries
    )
    return out


def write(db: Session, user: User, wanted: ApplySetup) -> bool:
    """Returns whether the profile changed, so that jobs have to be scored again."""
    before = read(db, user)
    now = profiles.get_profile(db, user.id)
    rows = _rows(db, user.id)

    def keep(topic: str, question: str, where: list[str], value: str | None) -> None:
        if value:
            store(db, user.id, topic, question, where, value)
        elif row := rows.get(key_of(topic, "", where)):
            db.delete(row)

    for topic, question in GENERAL.items():
        if getattr(wanted, topic) != getattr(before, topic):
            keep(topic, question, [], getattr(wanted, topic))
    old = {c.country: c for c in before.countries}
    work = now.profile.work_authorization.model_copy(deep=True)
    work.country_of_residence = wanted.country_of_residence
    for c in wanted.countries:
        name, was = country_name(c.country), old.get(c.country)
        if was is None or c.salary != was.salary:
            keep("salary", SALARY.format(name), [c.country], c.salary)
        if c.permission is None:
            if was and was.permission is None:
                continue  # still open: what they said on a form stays
            for topic in PERMISSIONS:
                keep(topic, "", [c.country], None)
            continue
        for topic, (question, values) in PERMISSIONS.items():
            keep(topic, question.format(name), [c.country], values[c.permission])
        allowed = [x for x in work.authorized_countries if x != c.country]
        if c.permission == "free":
            allowed = sorted({*allowed, c.country})
        work.authorized_countries = allowed
    personal = now.profile.personal.model_copy(
        update={field: getattr(wanted, field) for field in PERSONAL}
    )
    if not personal.full_name and personal.first_name and personal.last_name:
        personal.full_name = f"{personal.first_name} {personal.last_name}"
    preferences = now.preferences.model_copy(update={"open_to_relocation": wanted.relocation})
    if work.requires_sponsorship is None and any(
        c.permission == "sponsor" for c in wanted.countries
    ):
        work.requires_sponsorship = "yes"
    update = ProfileUpdate(
        base_version=now.version_no,
        personal=personal,
        work_authorization=work,
        preferences=preferences,
    )
    after = profiles.update_profile(db, user.id, update)  # commits all of this
    return after.version_no != now.version_no
