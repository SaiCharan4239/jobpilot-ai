from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, Db
from app.schemas.automation import MarkRead, NotificationOut, NotificationPage
from app.services import notifications as service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
def list_notifications(
    user: CurrentUser,
    db: Db,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=0, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationPage:
    rows, total, unread = service.list_page(db, user.id, unread_only, limit, offset)
    return NotificationPage(
        items=[
            NotificationOut(**{key: getattr(n, key) for key in NotificationOut.model_fields})
            for n in rows
        ],
        total=total,
        unread=unread,
    )


@router.post("/read", status_code=204)
def mark_read(body: MarkRead, user: CurrentUser, db: Db) -> None:
    service.mark_read(db, user.id, body.ids)
