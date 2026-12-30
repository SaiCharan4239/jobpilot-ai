import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Response

from app.api.deps import CurrentUser, Db
from app.api.resumes import download_response
from app.core.errors import ApiError
from app.core.ratelimit import enforce
from app.schemas.applying import (
    AnswerBank,
    AnswersIn,
    ApplicationOut,
    ApplicationSummary,
    ApplySettingsIn,
    ApplySettingsOut,
    LiveEvents,
    OutcomeIn,
    SavedAnswerIn,
    SavedAnswerOut,
)
from app.services.applying import automatic, bank, live, service
from app.worker import tasks as work
from app.worker.dispatch import dispatch

router = APIRouter(tags=["applications"])


@router.get("/applications")
def list_all(user: CurrentUser, db: Db) -> list[ApplicationSummary]:
    return service.list_all(db, user.id)


@router.get("/jobs/{job_id}/application")
def for_job(job_id: uuid.UUID, user: CurrentUser, db: Db) -> ApplicationSummary | None:
    return service.for_job(db, user.id, job_id)


@router.post("/jobs/{job_id}/application", status_code=202)
def apply(
    job_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ApplicationSummary:
    """The agent fills in the form, checks everything and sends it, without asking again."""
    enforce("apply", str(user.id), 60, 3600)
    application_id = service.request(db, user.id, job_id)
    tasks.add_task(dispatch, work.apply_waiting, here=False)
    return ApplicationSummary(**service._summary(service.get(db, user.id, application_id)))


@router.get("/applications/{application_id}")
def read(application_id: uuid.UUID, user: CurrentUser, db: Db) -> ApplicationOut:
    return service.read(db, user, application_id)


@router.put("/applications/{application_id}/answers")
def answer(
    application_id: uuid.UUID, body: AnswersIn, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ApplicationOut:
    """Answer open questions. Once none is left, the agent goes on and sends the application."""
    if service.answer(db, user, application_id, body.answers):
        tasks.add_task(dispatch, work.apply_waiting, here=False)
    return service.read(db, user, application_id)


@router.post("/applications/{application_id}/retry")
def retry(
    application_id: uuid.UUID, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ApplicationOut:
    enforce("apply", str(user.id), 60, 3600)
    service.retry(db, user.id, application_id)
    tasks.add_task(dispatch, work.apply_waiting, here=False)
    return service.read(db, user, application_id)


@router.post("/applications/{application_id}/cancel")
def cancel(application_id: uuid.UUID, user: CurrentUser, db: Db) -> ApplicationOut:
    service.cancel(db, user.id, application_id)
    return service.read(db, user, application_id)


@router.post("/applications/{application_id}/outcome")
def outcome(
    application_id: uuid.UUID, body: OutcomeIn, user: CurrentUser, db: Db
) -> ApplicationOut:
    """The user applied by hand, or found out whether an application arrived."""
    service.report(db, user.id, application_id, body.sent)
    return service.read(db, user, application_id)


@router.get("/applications/{application_id}/live", response_class=Response)
def live_picture(application_id: uuid.UUID, user: CurrentUser, db: Db) -> Response:
    """The page that waits for a person, as it is now. 204 while there is no picture yet."""
    if service.get(db, user.id, application_id).status != "needs_you":
        raise ApiError(409, "not_open", "The page is not open any more.")
    data = live.picture(application_id)
    return Response(data, media_type="image/jpeg") if data else Response(status_code=204)


@router.post("/applications/{application_id}/live", status_code=204)
def live_input(application_id: uuid.UUID, body: LiveEvents, user: CurrentUser, db: Db) -> None:
    if service.get(db, user.id, application_id).status != "needs_you":
        raise ApiError(409, "not_open", "The page is not open any more.")
    enforce("live", str(user.id), 1200, 60)
    live.send(application_id, body.events)


@router.get("/applications/{application_id}/picture/{name}", response_class=Response)
def picture(
    application_id: uuid.UUID, name: Literal["filled", "confirmation"], user: CurrentUser, db: Db
) -> Response:
    data = service.picture(db, user.id, application_id, name)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.get("/applications/{application_id}/resume", response_class=Response)
def resume(application_id: uuid.UUID, user: CurrentUser, db: Db) -> Response:
    """The file exactly as it was sent."""
    return download_response(*service.sent_resume(db, user.id, application_id))


@router.get("/apply-settings")
def read_settings(user: CurrentUser, db: Db) -> ApplySettingsOut:
    return automatic.read_settings(db, user.id)


@router.put("/apply-settings")
def write_settings(
    body: ApplySettingsIn, user: CurrentUser, db: Db, tasks: BackgroundTasks
) -> ApplySettingsOut:
    if automatic.write_settings(db, user.id, body):
        tasks.add_task(dispatch, work.apply_automatically, str(user.id), here=False)
    return automatic.read_settings(db, user.id)


@router.get("/answers")
def answers(user: CurrentUser, db: Db) -> AnswerBank:
    return bank.read(db, user)


@router.post("/answers", status_code=201)
def add_answer(body: SavedAnswerIn, user: CurrentUser, db: Db) -> SavedAnswerOut:
    return bank.add(db, user.id, body)


@router.put("/answers/{answer_id}")
def change_answer(
    answer_id: uuid.UUID, body: SavedAnswerIn, user: CurrentUser, db: Db
) -> SavedAnswerOut:
    return bank.change(db, user.id, answer_id, body)


@router.delete("/answers/{answer_id}", status_code=204)
def delete_answer(answer_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    bank.delete(db, user.id, answer_id)
