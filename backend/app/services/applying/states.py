"""The states of an application, and telling the user about a change."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Application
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


def name_of(app: Application) -> str:
    return f"{app.snapshot['title']} at {app.snapshot['company']}"


def move(db: Session, app: Application, status: str, message: str | None) -> None:
    """Change the state, and notify about it. Does not commit."""
    app.status, app.message = status, message and message[:500]
    app.alerted_at = None
    app.updated_at = now = datetime.now(UTC)
    settle(db, app.user_id, f"application:{app.id}:")
    if status in TITLES:
        notify(
            db,
            app.user_id,
            "application",
            f"application:{app.id}:{status}:{int(now.timestamp() * 1000)}",
            TITLES[status].format(name_of(app)),
            f"/applications/{app.id}",
            message or "",
        )


def file_keys(app: Application) -> list[str]:
    keys = list((app.pictures or {}).values())
    return keys + ([app.resume_file["key"]] if app.resume_file else [])
