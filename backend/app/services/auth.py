import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.security import hash_password, new_token, token_digest, verify_password
from app.models import EmailToken, User, UserSession
from app.services import audit
from app.services.automation.schedules import create_defaults
from app.services.profile import create_empty_profile


def _find(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def issue_email_token(db: Session, user_id: uuid.UUID, purpose: str) -> str:
    """Create a token, replacing any earlier one for the same purpose."""
    s = get_settings()
    ttl = (
        timedelta(hours=s.email_verification_ttl_hours)
        if purpose == "verify_email"
        else timedelta(minutes=s.password_reset_ttl_minutes)
    )
    db.execute(
        delete(EmailToken).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose)
    )
    token = new_token()
    db.add(
        EmailToken(
            user_id=user_id,
            purpose=purpose,
            token_digest=token_digest(token),
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    return token


def _lock_token(db: Session, token: str, purpose: str) -> tuple[EmailToken, User]:
    row = db.scalar(
        select(EmailToken)
        .where(EmailToken.token_digest == token_digest(token), EmailToken.purpose == purpose)
        .with_for_update()
    )
    if row is None or row.expires_at <= datetime.now(UTC):
        raise ApiError(400, "invalid_token", "This link has expired or was already used.")
    user = db.get(User, row.user_id)
    assert user is not None  # foreign key cascades
    return row, user


def register(db: Session, email: str, password: str) -> str | None:
    """Return a verification token, or None when a verified account already exists."""
    hashed = hash_password(password)  # always computed, so timing is the same either way
    user_id = db.scalar(
        insert(User)
        .values(id=uuid.uuid4(), email=email, password_hash=hashed)
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User.id)
    )
    if user_id is not None:
        create_empty_profile(db, user_id)
        create_defaults(db, user_id)
        audit.record(db, "auth.registered", user_id)
    else:
        user = _find(db, email)
        if user is None or user.email_verified_at:
            db.rollback()
            return None
        user.password_hash = hashed
        user_id = user.id
    token = issue_email_token(db, user_id, "verify_email")
    db.commit()
    return token


def resend_verification(db: Session, email: str) -> str | None:
    user = _find(db, email)
    if user is None or user.email_verified_at:
        return None
    token = issue_email_token(db, user.id, "verify_email")
    db.commit()
    return token


def _start_session(db: Session, user: User, user_agent: str | None) -> str:
    now = datetime.now(UTC)
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now)
    )
    token = new_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_digest=token_digest(token),
            expires_at=now + timedelta(days=get_settings().session_ttl_days),
            user_agent=(user_agent or "")[:300] or None,
        )
    )
    return token


def verify_email(db: Session, token: str, password: str, user_agent: str | None) -> str:
    row, user = _lock_token(db, token, "verify_email")
    if not verify_password(password, user.password_hash):
        raise ApiError(
            400,
            "wrong_password",
            "That password does not match. Try again, or reset your password.",
        )
    user.email_verified_at = datetime.now(UTC)
    db.delete(row)
    audit.record(db, "auth.email_verified", user.id)
    session = _start_session(db, user, user_agent)
    db.commit()
    return session


def login(db: Session, email: str, password: str, user_agent: str | None) -> str:
    user = _find(db, email)
    if not verify_password(password, user.password_hash if user else None) or user is None:
        if user:
            audit.record(db, "auth.login_failed", user.id)
            db.commit()
        raise ApiError(401, "bad_credentials", "The email or password is not correct.")
    if user.email_verified_at is None:
        raise ApiError(403, "email_not_verified", "Confirm your email address before logging in.")
    session = _start_session(db, user, user_agent)
    audit.record(db, "auth.login", user.id)
    db.commit()
    return session


def request_password_reset(db: Session, email: str) -> str | None:
    user = _find(db, email)
    if user is None:
        return None
    token = issue_email_token(db, user.id, "reset_password")
    audit.record(db, "auth.password_reset_requested", user.id)
    db.commit()
    return token


def reset_password(db: Session, token: str, password: str) -> None:
    row, user = _lock_token(db, token, "reset_password")
    user.password_hash = hash_password(password)
    # Opening the emailed link also proves control of the inbox.
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)
    db.delete(row)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.record(db, "auth.password_reset", user.id)
    db.commit()


def change_password(db: Session, user: User, session: UserSession, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise ApiError(400, "wrong_password", "Your current password is not correct.")
    user.password_hash = hash_password(new)
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != session.id)
    )
    audit.record(db, "auth.password_changed", user.id)
    db.commit()


def resolve_session(db: Session, token: str) -> tuple[User, UserSession] | None:
    row = db.execute(
        select(User, UserSession)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_digest == token_digest(token),
            UserSession.expires_at > datetime.now(UTC),
        )
    ).first()
    return (row[0], row[1]) if row else None
