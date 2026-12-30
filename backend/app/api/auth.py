import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, Response
from sqlalchemy import delete, select

from app.api.deps import SESSION_COOKIE, Auth, ClientIp, CurrentUser, Db
from app.core.config import get_settings
from app.core.errors import ApiError, not_found
from app.core.ratelimit import enforce
from app.models import UserSession
from app.schemas.auth import (
    Credentials,
    EmailOnly,
    EmailVerification,
    Message,
    PasswordChange,
    PasswordReset,
    Registration,
    SessionOut,
    UserOut,
)
from app.services import auth as service
from app.services import email as mail

router = APIRouter(prefix="/auth", tags=["auth"])
UserAgent = Annotated[str | None, Header(alias="user-agent")]


def _limit(scope: str, ip: str, email: str | None = None) -> None:
    enforce(f"{scope}:ip", ip, 30, 900)
    if email:
        enforce(f"{scope}:email", email, 10, 900)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=s.session_ttl_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/register", status_code=202)
def register(body: Registration, db: Db, ip: ClientIp, tasks: BackgroundTasks) -> Message:
    """The answer is the same whether or not the address already has an account."""
    _limit("register", ip, body.email)
    if not get_settings().may_sign_up(body.email):
        raise ApiError(403, "not_invited", "This site is by invitation. Ask its owner to add you.")
    token = service.register(db, body.email, body.password)
    if token:
        tasks.add_task(mail.send_verification, body.email, token)
    else:
        tasks.add_task(mail.send_account_exists, body.email)
    return Message(message="Check your email to continue.")


@router.post("/resend-verification", status_code=202)
def resend(body: EmailOnly, db: Db, ip: ClientIp, tasks: BackgroundTasks) -> Message:
    _limit("resend", ip, body.email)
    if token := service.resend_verification(db, body.email):
        tasks.add_task(mail.send_verification, body.email, token)
    return Message(message="If the address needs confirming, a new link is on its way.")


@router.post("/verify-email", status_code=204)
def verify(
    body: EmailVerification, db: Db, ip: ClientIp, response: Response, user_agent: UserAgent = None
) -> None:
    _limit("verify", ip)
    _set_cookie(response, service.verify_email(db, body.token, body.password, user_agent))


@router.post("/login", status_code=204)
def login(
    body: Credentials, db: Db, ip: ClientIp, response: Response, user_agent: UserAgent = None
) -> None:
    _limit("login", ip, body.email)
    _set_cookie(response, service.login(db, body.email, body.password, user_agent))


@router.post("/logout", status_code=204)
def logout(auth: Auth, db: Db, response: Response) -> None:
    db.delete(auth[1])
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/forgot-password", status_code=202)
def forgot(body: EmailOnly, db: Db, ip: ClientIp, tasks: BackgroundTasks) -> Message:
    _limit("forgot", ip, body.email)
    if token := service.request_password_reset(db, body.email):
        tasks.add_task(mail.send_password_reset, body.email, token)
    return Message(message="If the address has an account, a reset link is on its way.")


@router.post("/reset-password", status_code=204)
def reset(body: PasswordReset, db: Db, ip: ClientIp) -> None:
    _limit("reset", ip)
    service.reset_password(db, body.token, body.password)


@router.post("/change-password", status_code=204)
def change(body: PasswordChange, auth: Auth, db: Db) -> None:
    user, session = auth
    enforce("password", str(user.id), 10, 900)
    service.change_password(db, user, session, body.current_password, body.new_password)


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut(id=user.id, email=user.email, created_at=user.created_at, timezone=user.timezone)


@router.get("/sessions")
def sessions(auth: Auth, db: Db) -> list[SessionOut]:
    user, current = auth
    rows = db.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
    )
    return [
        SessionOut(
            id=s.id,
            created_at=s.created_at,
            expires_at=s.expires_at,
            user_agent=s.user_agent,
            is_current=s.id == current.id,
        )
        for s in rows
    ]


@router.delete("/sessions/{session_id}", status_code=204)
def revoke(session_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    result = db.execute(
        delete(UserSession)
        .where(UserSession.id == session_id, UserSession.user_id == user.id)
        .returning(UserSession.id)
    ).first()
    if result is None:
        raise not_found("Session")
    db.commit()
