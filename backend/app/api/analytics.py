from fastapi import APIRouter

from app.api.deps import CurrentUser, Db
from app.schemas.analytics import AnalyticsOut, Period
from app.services import analytics as service

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("")
def overview(user: CurrentUser, db: Db, period: Period = "12m") -> AnalyticsOut:
    """The period is about when applications were sent. Everything about jobs is as of now."""
    return service.overview(db, user.id, period)
