import uuid

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import CurrentUser, Db
from app.models import CompanySource, Schedule, UserCompany, UserPreferences
from app.schemas.automation import AutomationOut, ScheduleIn, ScheduleOut, TimezoneIn
from app.services.automation import heartbeat
from app.services.automation import schedules as service

router = APIRouter(prefix="/automation", tags=["automation"])


def _out(row: Schedule) -> ScheduleOut:
    return ScheduleOut(**{key: getattr(row, key) for key in ScheduleOut.model_fields})


@router.get("")
def overview(user: CurrentUser, db: Db) -> AutomationOut:
    connected = db.scalar(
        select(func.count(func.distinct(UserCompany.id)))
        .join(CompanySource, CompanySource.company_id == UserCompany.company_id)
        .where(UserCompany.user_id == user.id, UserCompany.monitoring)
    )
    paused = db.scalar(
        select(UserPreferences.search_paused).where(UserPreferences.user_id == user.id)
    )
    return AutomationOut(
        timezone=user.timezone,
        paused=bool(paused),
        connected_companies=connected or 0,
        worker_running=heartbeat.is_running(),
        schedules=[_out(row) for row in service.list_schedules(db, user.id)],
    )


@router.put("/timezone", status_code=204)
def set_timezone(body: TimezoneIn, user: CurrentUser, db: Db) -> None:
    if body.detected and user.timezone:
        return
    service.set_timezone(db, user, body.timezone)


@router.post("/schedules", status_code=201)
def create(body: ScheduleIn, user: CurrentUser, db: Db) -> ScheduleOut:
    return _out(service.create(db, user, body))


@router.put("/schedules/{schedule_id}")
def update(schedule_id: uuid.UUID, body: ScheduleIn, user: CurrentUser, db: Db) -> ScheduleOut:
    return _out(service.update(db, user, schedule_id, body))


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete(schedule_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.delete(db, user.id, schedule_id)
