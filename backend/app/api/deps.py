from typing import Annotated

from fastapi import Cookie, Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.ratelimit import enforce
from app.models import User, UserSession
from app.services.auth import resolve_session

SESSION_COOKIE = "jobpilot_session"
Db = Annotated[Session, Depends(get_db)]


def current_auth(
    db: Db, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None
) -> tuple[User, UserSession]:
    found = resolve_session(db, token) if token else None
    if found is None:
        raise ApiError(401, "not_logged_in", "Log in to continue.")
    # Far more than the pages need, and little enough that one account cannot slow down the rest.
    enforce("requests", str(found[0].id), 1500, 60)
    return found


Auth = Annotated[tuple[User, UserSession], Depends(current_auth)]


def current_user(auth: Auth) -> User:
    return auth[0]


CurrentUser = Annotated[User, Depends(current_user)]


def client_ip(request: Request) -> str:
    """Address as seen by the outermost trusted proxy. Entries to its left can be forged."""
    hops = get_settings().trusted_proxy_hops
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p]
    if hops > 0 and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


ClientIp = Annotated[str, Depends(client_ip)]
