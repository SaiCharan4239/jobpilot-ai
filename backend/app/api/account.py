from fastapi import APIRouter, Response

from app.api.deps import SESSION_COOKIE, CurrentUser, Db
from app.core.errors import ApiError
from app.core.ratelimit import enforce
from app.core.security import verify_password
from app.schemas.auth import PasswordConfirm
from app.services import account as service

router = APIRouter(prefix="/account", tags=["account"])


@router.get("/export", response_class=Response)
def export(user: CurrentUser, db: Db) -> Response:
    """Everything stored about the account, as a ZIP with data.json and the original files."""
    enforce("export", str(user.id), 5, 3600)
    return Response(
        service.export(db, user),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="jobpilot-export.zip"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/delete", status_code=204)
def delete(body: PasswordConfirm, user: CurrentUser, db: Db, response: Response) -> None:
    """Permanently delete the account, its files and its history."""
    enforce("password", str(user.id), 10, 900)
    if not verify_password(body.password, user.password_hash):
        raise ApiError(400, "wrong_password", "Your password is not correct.")
    service.delete_account(db, user)
    response.delete_cookie(SESSION_COOKIE, path="/")
