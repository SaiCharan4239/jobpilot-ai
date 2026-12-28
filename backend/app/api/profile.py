from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query

from app.api.deps import CurrentUser, Db
from app.schemas.common import Strict
from app.schemas.profile import (
    ProfileOut,
    ProfileUpdate,
    ProfileVersionDetail,
    ProfileVersionOut,
)
from app.services import profile as service
from app.worker import tasks as work
from app.worker.dispatch import dispatch

router = APIRouter(prefix="/profile", tags=["profile"])


class Restore(Strict):
    base_version: int


@router.get("")
def read(user: CurrentUser, db: Db) -> ProfileOut:
    return service.get_profile(db, user.id)


@router.patch("")
def update(body: ProfileUpdate, user: CurrentUser, db: Db, tasks: BackgroundTasks) -> ProfileOut:
    """Replace the sections present in the body. Saves a new version if anything changed."""
    saved = service.update_profile(db, user.id, body)
    if saved.version_no != body.base_version:
        tasks.add_task(dispatch, work.score_jobs, str(user.id))
    return saved


@router.get("/versions")
def versions(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ProfileVersionOut]:
    return [
        ProfileVersionOut(
            version_no=v.version_no, created_at=v.created_at, changed_sections=v.changed_sections
        )
        for v in service.list_versions(db, user.id, limit)
    ]


@router.get("/versions/{version_no}")
def version(version_no: int, user: CurrentUser, db: Db) -> ProfileVersionDetail:
    v = service.get_version(db, user.id, version_no)
    return ProfileVersionDetail.model_validate(
        {
            "version_no": v.version_no,
            "created_at": v.created_at,
            "changed_sections": v.changed_sections,
            "profile": v.document,
            "preferences": v.preferences,
        }
    )


@router.post("/versions/{version_no}/restore")
def restore(
    version_no: int, body: Restore, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ProfileOut:
    saved = service.restore_version(db, user.id, version_no, body.base_version)
    tasks.add_task(dispatch, work.score_jobs, str(user.id))
    return saved
