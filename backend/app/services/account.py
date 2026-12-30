"""Data export and account deletion."""

import io
import json
import logging
import uuid
import zipfile
from collections.abc import Iterable

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models import (
    Application,
    ApplicationAttempt,
    ApplicationEvent,
    ApplySettings,
    AuditLog,
    DiscoveryRun,
    EmailDelivery,
    EmailPreferences,
    EmailSchedule,
    Interview,
    Job,
    Notification,
    SavedAnswer,
    Schedule,
    ShortlistedJob,
    User,
    UserCompany,
)
from app.models.base import Base
from app.services import audit
from app.services.profile import get_profile, list_versions
from app.services.resume.service import list_resumes
from app.services.storage import get_store

log = logging.getLogger(__name__)


def _own(db: Session, table: type, user_id: uuid.UUID) -> Iterable:
    return db.scalars(
        select(table).where(table.user_id == user_id).order_by(table.created_at, table.id)
    )


def _plain(row: Base) -> dict:
    return {
        column.key: getattr(row, column.key)
        for column in inspect(row).mapper.column_attrs
        if column.key != "user_id"
    }


def export(db: Session, user: User) -> bytes:
    profile = get_profile(db, user.id)
    resumes = []
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for resume in list_resumes(db, user.id):
            versions = []
            for v in resume.versions:
                path = None
                if v.storage_key:
                    path = f"resumes/{resume.id}/v{v.version_no}-{v.filename}"
                    archive.writestr(path, get_store().load(v.storage_key))
                versions.append(
                    {
                        "id": v.id,
                        "version": v.version_no,
                        "source": v.source,
                        "created_at": v.created_at,
                        "file": path,
                        "content": v.content,
                    }
                )
            resumes.append(
                {
                    "title": resume.title,
                    "is_primary": resume.is_primary,
                    "is_tailored": resume.is_tailored,
                    "versions": versions,
                }
            )
        applications = []
        for row in _own(db, Application, user.id):
            files = {}
            if row.resume_file:
                files["resume"] = (row.resume_file["key"], row.resume_file["name"])
            for name, key in (row.pictures or {}).items():
                files[name] = (key, f"{name}.jpg")
            for key, name in files.values():
                archive.writestr(f"applications/{row.id}/{name}", get_store().load(key))
            plain = _plain(row) | {"resume_file": None, "pictures": None}
            applications.append(plain | {"files": [name for _, name in files.values()]})
        data = {
            "account": {"email": user.email, "created_at": user.created_at},
            "profile": profile.profile.model_dump(mode="json"),
            "preferences": profile.preferences.model_dump(mode="json"),
            "profile_versions": [
                {
                    "version": v.version_no,
                    "created_at": v.created_at,
                    "profile": v.document,
                    "preferences": v.preferences,
                }
                for v in list_versions(db, user.id, 10_000)
            ],
            "resumes": resumes,
            "companies": [
                {
                    "name": c.name,
                    "careers_url": c.careers_url,
                    "category": c.category,
                    "industry": c.industry,
                    "country": c.country,
                    "monitoring": c.monitoring,
                }
                for c in db.scalars(select(UserCompany).where(UserCompany.user_id == user.id))
            ],
            "shortlist": [
                {
                    "job": job.title,
                    "url": job.url,
                    "choice": row.choice,
                    "status": row.status,
                    "suggestions": row.proposal,
                    "resume_version_id": row.resume_version_id,
                    "approved_at": row.approved_at,
                }
                for row, job in db.execute(
                    select(ShortlistedJob, Job)
                    .join(Job, Job.id == ShortlistedJob.job_id)
                    .where(ShortlistedJob.user_id == user.id)
                )
            ],
            "applications": applications,
            "application_attempts": [_plain(row) for row in _own(db, ApplicationAttempt, user.id)],
            "application_history": [_plain(row) for row in _own(db, ApplicationEvent, user.id)],
            "interviews": [_plain(row) for row in _own(db, Interview, user.id)],
            "application_settings": [_plain(row) for row in _own(db, ApplySettings, user.id)],
            "saved_answers": [_plain(row) for row in _own(db, SavedAnswer, user.id)],
            "timezone": user.timezone,
            "automation": [_plain(row) for row in _own(db, Schedule, user.id)],
            "searches": [_plain(row) for row in _own(db, DiscoveryRun, user.id)],
            "email_preferences": [_plain(row) for row in _own(db, EmailPreferences, user.id)],
            "email_schedule": [_plain(row) for row in _own(db, EmailSchedule, user.id)],
            "emails": [_plain(row) for row in _own(db, EmailDelivery, user.id)],
            "notifications": [_plain(row) for row in _own(db, Notification, user.id)],
            "activity": [
                {"at": row.created_at, "action": row.action, "details": row.details}
                for row in db.scalars(
                    select(AuditLog)
                    .where(AuditLog.user_id == user.id)
                    .order_by(AuditLog.created_at)
                )
            ],
        }
        archive.writestr("data.json", json.dumps(data, default=str, ensure_ascii=False, indent=2))
    audit.record(db, "account.exported", user.id)
    db.commit()
    return out.getvalue()


def delete_account(db: Session, user: User) -> None:
    user_id = user.id
    db.delete(user)  # everything else cascades in the database
    db.flush()
    audit.record(db, "account.deleted", None)
    db.commit()
    try:
        get_store().delete_user(user_id)
    except Exception:
        log.exception("Files of deleted account %s are still in storage", user_id)
