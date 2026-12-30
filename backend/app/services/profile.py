"""Profile and preferences, with an immutable version written on every change."""

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError, not_found
from app.models import Resume, ResumeVersion, UserPreferences, UserProfile, UserProfileVersion
from app.schemas.profile import (
    Completeness,
    MissingItem,
    Preferences,
    ProfileDocument,
    ProfileOut,
    ProfileUpdate,
)
from app.schemas.resume import ProfileChange, ProfileComparison, ResumeContent
from app.services import audit
from app.services.resume.compare import Difference, Document, compare, document_of, take_over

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


def _words(name: str | None) -> set[str]:
    return set((name or "").casefold().split())


def _drop_old_split(before: Document, after: Document) -> None:
    """First and last name of an earlier full name would be sent to companies unnoticed."""
    old, new = before.get("personal", {}), after["personal"]
    parts = (new["first_name"], new["last_name"])
    if (old.get("first_name"), old.get("last_name")) != parts or old.get("full_name") == new[
        "full_name"
    ]:
        return
    if new["full_name"] and not (_words(parts[0]) | _words(parts[1])) <= _words(new["full_name"]):
        new["first_name"] = new["last_name"] = None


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
    _drop_old_split(before, after)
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


def keep_name(db: Session, user_id: uuid.UUID, parts: dict[str, str]) -> tuple[int, int]:
    """Remember how the name is split, as the user entered it on a form. Commits.

    Returns the version before and after."""
    profile, _ = _load(db, user_id)
    before = profile.version_no
    personal = dict(profile.document["personal"]) | parts
    return before, _save(db, user_id, None, {"personal": personal}, None).version_no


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


def _comparable(document: ProfileDocument) -> Document:
    data = document.model_dump(mode="json")
    keys = ("personal", "experience", "education", "projects", "certifications", "achievements")
    return {**{key: data[key] for key in keys}, "skills": data["skills"]["technical"]}


def _resume_document(content: ResumeContent) -> Document:
    """The resume in the shape of the profile."""
    document = document_of(content)
    links = document["personal"].pop("links")
    for url in links:
        kind = next((k for k in ("linkedin", "github") if f"{k}.com/" in url), "portfolio")
        document["personal"].setdefault(f"{kind}_url", url)
    return document


def _differences(
    db: Session, user_id: uuid.UUID, document: ProfileDocument, content: ResumeContent
) -> list[Difference]:
    stored = db.scalars(
        select(ResumeVersion.content)
        .join(Resume)
        .where(
            Resume.user_id == user_id,
            ResumeVersion.source == "upload",
            ResumeVersion.parse_status == "done",
        )
    )
    readings = [_resume_document(ResumeContent.model_validate(c)) for c in stored if c]
    new = _resume_document(content)
    # Resumes rarely separate the two kinds of skills; keep the person's own functional list.
    functional = {s.casefold() for s in document.skills.functional}
    new["skills"] = [s for s in new["skills"] if s.casefold() not in functional]
    return compare(_comparable(document), new, readings)


def compare_with_resume(
    db: Session, user_id: uuid.UUID, content: ResumeContent
) -> ProfileComparison:
    profile, _ = _load(db, user_id)
    found = _differences(db, user_id, ProfileDocument.model_validate(profile.document), content)
    return ProfileComparison(
        profile_version=profile.version_no,
        changes=[ProfileChange.model_validate(d, from_attributes=True) for d in found],
    )


def apply_resume(
    db: Session, user_id: uuid.UUID, content: ResumeContent, base_version: int, ids: list[str]
) -> ProfileOut:
    """Copy the chosen differences into the profile."""
    profile, _ = _load(db, user_id)
    current = ProfileDocument.model_validate(profile.document)
    wanted = set(ids)
    chosen = [d for d in _differences(db, user_id, current, content) if d.id in wanted]
    after = take_over(_comparable(current), chosen)
    after["skills"] = {"technical": after["skills"], "functional": current.skills.functional}
    return _save(db, user_id, base_version, after, None)
