"""The states of an application, and telling the user about a change."""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Application, ApplicationEvent
from app.services.notifications import notify, settle

WORKING = ("running", "needs_you")
# The user has to do something.
WAITING = ("needs_info", "needs_you", "by_hand", "unclear", "failed")
LEASE = timedelta(minutes=3)

TITLES = {
    "submitted": "Application sent: {}",
    "needs_info": "Your answer is needed: {}",
    "needs_you": "The website wants to see a person: {}",
    "by_hand": "Apply yourself: {}",
    "unclear": "Check whether this arrived: {}",
    "failed": "Application not sent: {}",
}

KINDS = {
    "phone": "Phone interview",
    "video": "Video interview",
    "onsite": "Interview on site",
    "assessment": "Assessment due",
    "other": "Appointment",
}


def name_of(app: Application) -> str:
    return f"{app.title} at {app.company}"


def record(
    db: Session,
    app: Application,
    kind: str,
    by: str,
    note: str | None = None,
    happened_on: date | None = None,
) -> None:
    """Add to the history of an application. Does not commit."""
    db.add(
        ApplicationEvent(
            id=uuid.uuid4(),
            user_id=app.user_id,
            application_id=app.id,
            kind=kind,
            by=by,
            note=note,
            happened_on=happened_on,
            created_at=datetime.now(UTC),
        )
    )


def move(
    db: Session, app: Application, status: str, message: str | None, by: str = "agent",
    title: str | None = None,
) -> None:  # fmt: skip
    """Change the state, add it to the history, and notify about it. Does not commit."""
    app.status, app.message = status, message and message[:500]
    app.alerted_at = None
    app.stage = "applied" if status == "submitted" else None
    if status != "running":
        record(db, app, "applied" if status == "submitted" else status, by, app.message)
    app.updated_at = now = datetime.now(UTC)
    settle(db, app.user_id, f"application:{app.id}:")
    if status in TITLES:
        notify(
            db,
            app.user_id,
            "application",
            f"application:{app.id}:{status}:{int(now.timestamp() * 1000)}",
            title or TITLES[status].format(name_of(app)),
            f"/applications/{app.id}",
            message or "",
        )


def file_keys(app: Application) -> list[str]:
    keys = list((app.pictures or {}).values())
    return keys + ([app.resume_file["key"]] if app.resume_file else [])
