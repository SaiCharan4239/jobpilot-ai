"""The answer bank: what the profile answers, and what the user added."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError, not_found
from app.models import SavedAnswer, User
from app.schemas.applying import AnswerBank, FormField, KnownDetail, SavedAnswerIn, SavedAnswerOut
from app.services.applying.answers import country_name, store
from app.services.applying.questions import (
    FROM_PROFILE,
    PER_COUNTRY,
    classify,
    countries_in,
    is_secret,
)
from app.services.matching.service import load_person

COMMON = [
    "What is your notice period?",
    "What is your earliest start date?",
    "How did you hear about this job?",
    "What are your salary expectations?",
    "Will you require visa sponsorship to work in this country?",
    "Are you willing to relocate?",
]


def _out(row: SavedAnswer) -> SavedAnswerOut:
    return SavedAnswerOut(
        id=row.id,
        question=row.question,
        topic=row.topic,
        countries=[c for c in row.countries.split(",") if c],
        value=row.value["value"],
        updated_at=row.updated_at,
        last_used_at=row.last_used_at,
    )


def read(db: Session, user: User) -> AnswerBank:
    person = load_person(db, user.id)
    p, w, prefs = person.document.personal, person.document.work_authorization, person.preferences
    current = next((e for e in person.document.experience if e.is_current), None)
    years = p.total_experience_years
    sponsorship = {"yes": "Yes, unless a country is listed above", "no": "No"}
    known = [
        KnownDetail(label="Name", value=p.full_name, page="profile"),
        KnownDetail(label="Email", value=user.email, page="profile"),
        KnownDetail(label="Phone", value=p.phone, page="profile"),
        KnownDetail(label="Location", value=p.location, page="profile"),
        KnownDetail(
            label="Country of residence", value=country_name(w.country_of_residence), page="profile"
        ),
        KnownDetail(label="LinkedIn", value=p.linkedin_url, page="profile"),
        KnownDetail(label="GitHub", value=p.github_url, page="profile"),
        KnownDetail(label="Website", value=p.portfolio_url, page="profile"),
        KnownDetail(
            label="Current company", value=current.company if current else None, page="profile"
        ),
        KnownDetail(label="Years of experience", value=f"{years:g}" if years else None,
                    page="profile"),
        KnownDetail(
            label="May work without a visa in",
            value=", ".join(filter(None, map(country_name, w.authorized_countries))) or None,
            page="profile",
        ),
        KnownDetail(
            label="Needs visa sponsorship",
            value=sponsorship.get(w.requires_sponsorship or ""),
            page="profile",
        ),
        KnownDetail(
            label="Willing to relocate",
            value={True: "Yes", False: "No", None: None}[prefs.open_to_relocation],
            page="preferences",
        ),
    ]  # fmt: skip
    rows = db.scalars(
        select(SavedAnswer)
        .where(SavedAnswer.user_id == user.id)
        .order_by(SavedAnswer.updated_at.desc())
    ).all()
    have = {row.topic for row in rows if row.topic}
    topics = [(q, classify(FormField(key="", label=q, kind="text")).topic) for q in COMMON]
    return AnswerBank(
        known=known,
        saved=[_out(row) for row in rows],
        suggested=[q for q, topic in topics if topic not in have],
    )


def _checked(wanted: SavedAnswerIn) -> tuple[str | None, list[str]]:
    """The topic of a question and the countries it is for."""
    f = classify(FormField(key="", label=wanted.question, kind="text"))
    if is_secret(wanted.question):
        raise ApiError(422, "secret", "Such numbers are not kept here. Enter them where needed.")
    if f.personal_choice:
        raise ApiError(
            422, "personal", "Personal questions and consent are not answered from the answer bank."
        )
    if f.topic in FROM_PROFILE:
        raise ApiError(422, "in_profile", "This is answered from your profile. Change it there.")
    countries = sorted({c.upper() for c in wanted.countries} | countries_in(wanted.question))
    if any(country_name(c) is None for c in countries):
        raise ApiError(422, "unknown_country", "Choose countries from the list.")
    if f.topic in PER_COUNTRY and len(countries) != 1:
        raise ApiError(
            422, "country_needed", "This answer depends on the country. Choose one country for it."
        )
    return f.topic, countries


def add(db: Session, user_id: uuid.UUID, wanted: SavedAnswerIn) -> SavedAnswerOut:
    topic, countries = _checked(wanted)
    row = store(db, user_id, topic, wanted.question, countries, wanted.value)
    db.commit()
    return _out(row)


def _get(db: Session, user_id: uuid.UUID, answer_id: uuid.UUID) -> SavedAnswer:
    row = db.scalar(
        select(SavedAnswer)
        .where(SavedAnswer.id == answer_id, SavedAnswer.user_id == user_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("Answer")
    return row


def change(
    db: Session, user_id: uuid.UUID, answer_id: uuid.UUID, wanted: SavedAnswerIn
) -> SavedAnswerOut:
    old = _get(db, user_id, answer_id)
    topic, countries = _checked(wanted)
    row = store(db, user_id, topic, wanted.question, countries, wanted.value)
    if row.id != old.id:  # the question changed, so it is stored under another key
        db.delete(old)
    db.commit()
    return _out(row)


def delete(db: Session, user_id: uuid.UUID, answer_id: uuid.UUID) -> None:
    db.delete(_get(db, user_id, answer_id))
    db.commit()
