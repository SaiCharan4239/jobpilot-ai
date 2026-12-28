import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def record(db: Session, action: str, user_id: uuid.UUID | None, **details: object) -> None:
    """Add an audit entry to the caller's transaction. Never pass personal content in details."""
    db.add(AuditLog(action=action, user_id=user_id, details=details))
