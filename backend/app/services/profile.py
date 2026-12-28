"""Profile and preferences, with an immutable version written on every change."""

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError, not_found
from app.models import Resume, UserPreferences, UserProfile, UserProfileVersion
from app.schemas.profile import (
    Completeness,
    MissingItem,
    Preferences,
    ProfileDocument,
    ProfileOut,
    ProfileUpdate,
)
from app.schemas.resume import ResumeContent
from app.services import audit

PREFERENCE_FIELDS = tuple(Preferences.model_fields)


def _read_preferences(row: UserPreferences) -> Preferences:
    return Preferences.model_validate({f: getattr(row, f) for f in PREFERENCE_FIELDS})


def _load(
    db: Session, user_id: uuid.UUID, lock: bool = False
) -> tuple[UserProfile, UserPreferences]:
    query = select(UserProfile).where(UserProfile.user_id == user_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    profile = db.scalars(query).one()
    preferences = db.scalars(
        select(UserPreferences)
        .where(UserPreferences.user_id == user_id)
        .execution_options(populate_existing=lock)
    ).one()
    return profile, preferences


def _snapshot(
    db: Session, profile: UserProfile, preferences: Preferences, sections: list[str]
) -> None:
    db.add(
        UserProfileVersion(
            user_id=profile.user_id,
            version_no=profile.version_no,
            document=profile.document,
            preferences=preferences.model_dump(mode="json"),
            changed_sections=sections,
        )
    )


def create_empty_profile(db: Session, user_id: uuid.UUID) -> None:
    profile = UserProfile(
        user_id=user_id, version_no=1, document=ProfileDocument().model_dump(mode="json")
    )
    db.add_all([profile, UserPreferences(user_id=user_id)])
    _snapshot(db, profile, Preferences(), ["created"])


def completeness(
    db: Session, user_id: uuid.UUID, p: ProfileDocument, q: Preferences
) -> Completeness:
    own = select(Resume.id).where(Resume.user_id == user_id, ~Resume.is_tailored).limit(1)
    has_resume = db.scalar(own) is not None
    checks: list[tuple[bool, str, str, Any]] = [
        (has_resume, "resume", "Upload a resume", "resumes"),
        (bool(p.personal.full_name), "full_name", "Add your full name", "profile"),
        (bool(p.personal.phone), "phone", "Add a phone number", "profile"),
        (bool(p.personal.location), "location", "Add your current location", "profile"),
        (bool(p.experience), "experience", "Add work experience", "profile"),
        (bool(p.education), "education", "Add education", "profile"),
        (bool(p.skills.technical or p.skills.functional), "skills", "Add skills", "profile"),
        (
            bool(p.work_authorization.country_of_residence),
            "residence",
            "Add your country of residence",
            "profile",
        ),
        (
            p.work_authorization.requires_sponsorship is not None,
            "sponsorship",
            "Say whether you need visa sponsorship",
            "profile",
        ),
        (bool(q.target_roles), "target_roles", "Choose target roles", "preferences"),
        (bool(q.target_countries), "target_countries", "Choose target countries", "preferences"),
    ]
    missing = [
        MissingItem(key=k, label=label, page=page) for ok, k, label, page in checks if not ok
    ]
    return Completeness(
        percent=round(100 * (len(checks) - len(missing)) / len(checks)), missing=missing
    )


def _output(db: Session, profile: UserProfile, preferences: Preferences) -> ProfileOut:
    document = ProfileDocument.model_validate(profile.document)
    return ProfileOut(
        version_no=profile.version_no,
        updated_at=profile.updated_at,
        profile=document,
        preferences=preferences,
        completeness=completeness(db, profile.user_id, document, preferences),
    )


def get_profile(db: Session, user_id: uuid.UUID) -> ProfileOut:
    profile, row = _load(db, user_id)
    return _output(db, profile, _read_preferences(row))


def _save(
    db: Session,
    user_id: uuid.UUID,
    base_version: int | None,
    document_changes: dict[str, Any],
    preferences: Preferences | None,
) -> ProfileOut:
    profile, row = _load(db, user_id, lock=True)
    if base_version is not None and base_version != profile.version_no:
        db.rollback()
        raise ApiError(
            409,
            "stale_version",
            "Your profile was changed somewhere else. Reload the page, then edit again.",
        )
    before = profile.document
    after = ProfileDocument.model_validate({**before, **document_changes}).model_dump(mode="json")
    changed = [key for key in after if after[key] != before.get(key)]
    current = _read_preferences(row)
    if preferences is not None and preferences != current:
        changed.append("preferences")
        for field in PREFERENCE_FIELDS:
            value = getattr(preferences, field)
            setattr(row, field, value.model_dump() if isinstance(value, BaseModel) else value)
        current = preferences
    if changed:
        profile.document = after
        profile.version_no += 1
        _snapshot(db, profile, current, changed)
        audit.record(db, "profile.updated", user_id, version=profile.version_no, sections=changed)
    db.commit()
    db.refresh(profile)
    return _output(db, profile, current)


def update_profile(db: Session, user_id: uuid.UUID, update: ProfileUpdate) -> ProfileOut:
    changes = {
        key: value
        for key, value in update.model_dump(
            mode="json", exclude={"base_version", "preferences"}
        ).items()
        if value is not None
    }
    return _save(db, user_id, update.base_version, changes, update.preferences)


def list_versions(db: Session, user_id: uuid.UUID, limit: int) -> list[UserProfileVersion]:
    return list(
        db.scalars(
            select(UserProfileVersion)
            .where(UserProfileVersion.user_id == user_id)
            .order_by(UserProfileVersion.version_no.desc())
            .limit(limit)
        )
    )


def get_version(db: Session, user_id: uuid.UUID, version_no: int) -> UserProfileVersion:
    row = db.scalar(
        select(UserProfileVersion).where(
            UserProfileVersion.user_id == user_id, UserProfileVersion.version_no == version_no
        )
    )
    if row is None:
        raise not_found("Profile version")
    return row


def restore_version(
    db: Session, user_id: uuid.UUID, version_no: int, base_version: int
) -> ProfileOut:
    """Copy an old version forward as a new one. History is never rewritten."""
    old = get_version(db, user_id, version_no)
    return _save(
        db, user_id, base_version, old.document, Preferences.model_validate(old.preferences)
    )


def apply_resume(
    db: Session, user_id: uuid.UUID, content: ResumeContent, sections: list[str]
) -> ProfileOut:
    """Copy chosen resume sections into the profile. Empty resume fields never erase data."""
    profile, _ = _load(db, user_id)
    base_version = profile.version_no
    current = ProfileDocument.model_validate(profile.document)
    changes: dict[str, Any] = {}

    if "personal" in sections:
        personal = current.personal.model_dump(mode="json")
        found: dict[str, str | None] = {
            "full_name": content.full_name,
            "headline": content.headline,
            "phone": content.phone,
            "location": content.location,
            "summary": content.summary,
        }
        for url in content.links:
            if "linkedin.com/" in url:
                found["linkedin_url"] = url
            elif "github.com/" in url:
                found["github_url"] = url
            else:
                found.setdefault("portfolio_url", url)
        personal.update({k: v for k, v in found.items() if v})
        changes["personal"] = personal
    if "skills" in sections and content.skills:
        # Resumes rarely separate the two kinds; keep the person's own functional list.
        functional = {s.casefold() for s in current.skills.functional}
        changes["skills"] = {
            "technical": [s for s in content.skills if s.casefold() not in functional],
            "functional": current.skills.functional,
        }
    dumped = content.model_dump(mode="json")
    for key in ("experience", "education", "projects", "certifications", "achievements"):
        if key in sections and dumped[key]:
            changes[key] = dumped[key]
    return _save(db, user_id, base_version, changes, None)
