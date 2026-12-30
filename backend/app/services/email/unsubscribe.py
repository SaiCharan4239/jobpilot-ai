"""Links that stop emails without logging in. They do nothing else."""

import uuid
from typing import Literal

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt, encrypt
from app.core.errors import ApiError
from app.models import EmailPreferences
from app.services import audit

Stop = Literal["digest", "alerts", "all"]
_PREFIX = "unsubscribe"


def make_token(user_id: uuid.UUID, stop: Stop) -> str:
    # Encrypted and signed, so it cannot be made up for someone else. It does not expire.
    return encrypt(f"{_PREFIX}:{stop}:{user_id}".encode()).decode()


def _read(token: str) -> tuple[Stop, uuid.UUID]:
    try:
        prefix, stop, user_id = decrypt(token.encode()).decode().split(":")
        if prefix != _PREFIX or stop not in ("digest", "alerts", "all"):
            raise ValueError
        return stop, uuid.UUID(user_id)  # type: ignore[return-value]
    except (InvalidToken, ValueError) as exc:
        raise ApiError(400, "invalid_token", "This link is not valid.") from exc


def headers(user_id: uuid.UUID, stop: Stop) -> dict[str, str]:
    """The unsubscribe button of the mail program (RFC 8058)."""
    token = make_token(user_id, stop)
    url = f"{get_settings().frontend_url}/api/email/unsubscribe/one-click?token={token}"
    return {
        "List-Unsubscribe": f"<{url}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def page_url(user_id: uuid.UUID, stop: Stop) -> str:
    return f"{get_settings().frontend_url}/unsubscribe?token={make_token(user_id, stop)}"


def unsubscribe(db: Session, token: str, stop: Stop | None = None) -> None:
    """Without `stop`, ends the kind of email that the link came from."""
    default, user_id = _read(token)
    stop = stop or default
    row = db.scalar(
        select(EmailPreferences).where(EmailPreferences.user_id == user_id).with_for_update()
    )
    if row is None:  # the account was deleted, so nothing is sent anyway
        return
    if stop == "all":
        row.paused = True
    elif stop == "digest":
        row.digest_enabled = False
    else:
        row.alert_matches = row.alert_sponsorship = row.alert_resumes = False
        row.alert_applications = row.alert_submissions = row.alert_reminders = False
    audit.record(db, "email.unsubscribed", user_id, stop=stop)
    db.commit()
