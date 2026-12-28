import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select

from app.api.deps import ClientIp, CurrentUser, Db
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.ratelimit import enforce
from app.models import EmailDelivery, EmailPreferences, EmailSchedule, User
from app.schemas.automation import DeliveryOut, EmailOverview, EmailSettings, Unsubscribe
from app.services import audit
from app.services.automation.schedules import plan_digest
from app.services.email import queue, unsubscribe, webhook
from app.worker import tasks as work
from app.worker.dispatch import dispatch

router = APIRouter(prefix="/email", tags=["email"])
ON_SCHEDULE = ("frequency", "time", "weekdays")


def _rows(db: Db, user: User) -> tuple[EmailPreferences, EmailSchedule]:
    return (
        db.scalars(select(EmailPreferences).where(EmailPreferences.user_id == user.id)).one(),
        db.scalars(select(EmailSchedule).where(EmailSchedule.user_id == user.id)).one(),
    )


@router.get("")
def overview(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> EmailOverview:
    prefs, schedule = _rows(db, user)
    s = get_settings()
    mine = EmailDelivery.user_id == user.id
    deliveries = db.scalars(
        select(EmailDelivery).where(mine).order_by(EmailDelivery.created_at.desc()).limit(limit)
    )
    failed = db.scalar(
        select(func.count())
        .select_from(EmailDelivery)
        .where(
            mine,
            EmailDelivery.status.in_(("failed", "bounced")),
            EmailDelivery.created_at > datetime.now(UTC) - timedelta(days=30),
        )
    )
    on = prefs.digest_enabled and not prefs.paused and prefs.undeliverable_at is None
    return EmailOverview(
        address=user.email,
        timezone=user.timezone,
        settings=EmailSettings(
            **{
                key: getattr(schedule if key in ON_SCHEDULE else prefs, key)
                for key in EmailSettings.model_fields
            }
        ),
        next_digest_at=schedule.next_run_at if on else None,
        last_digest_at=schedule.last_sent_at,
        last_email_at=db.scalar(select(func.max(EmailDelivery.sent_at)).where(mine)),
        undeliverable_at=prefs.undeliverable_at,
        tracks_delivery=s.email_provider == "resend" and s.resend_webhook_secret is not None,
        deliveries=[
            DeliveryOut(
                id=d.id,
                kind=d.kind,
                subject=d.subject,
                status=d.status,
                attempts=d.attempts,
                error=d.error,
                created_at=d.created_at,
                sent_at=d.sent_at,
                next_attempt_at=d.next_attempt_at if d.status == "queued" else None,
            )
            for d in deliveries
        ],
        failed_last_30_days=failed or 0,
    )


@router.put("/settings", status_code=204)
def save(body: EmailSettings, user: CurrentUser, db: Db) -> None:
    prefs, schedule = _rows(db, user)
    for key, value in body.model_dump().items():
        setattr(schedule if key in ON_SCHEDULE else prefs, key, value)
    plan_digest(schedule, user.timezone, datetime.now(UTC))
    audit.record(db, "email.settings_changed", user.id)
    db.commit()


@router.post("/send-now", status_code=202)
def send_now(user: CurrentUser, db: Db, tasks: BackgroundTasks) -> None:
    """Send the summary as it would be now, to see what it looks like."""
    enforce("send-now", str(user.id), 5, 3600)
    delivery_id = queue.queue_preview(db, user.id)
    tasks.add_task(dispatch, work.send_email, str(delivery_id))


@router.post("/confirm-address", status_code=204)
def confirm_address(user: CurrentUser, db: Db) -> None:
    """After an email bounced, the user says that the address works again."""
    enforce("confirm-address", str(user.id), 5, 86400)
    prefs, _ = _rows(db, user)
    prefs.undeliverable_at = None
    db.commit()


@router.post("/unsubscribe", status_code=204)
def stop_emails(body: Unsubscribe, db: Db, ip: ClientIp) -> None:
    """From the link in an email, without logging in."""
    enforce("unsubscribe:ip", ip, 30, 900)
    unsubscribe.unsubscribe(db, body.token, body.stop)


@router.post("/unsubscribe/one-click", status_code=204)
def one_click(token: Annotated[str, Query(max_length=500)], db: Db) -> None:
    """The unsubscribe button of the mail program."""
    unsubscribe.unsubscribe(db, token)


@router.post("/webhooks/resend", status_code=204)
async def resend_events(
    request: Request,
    svix_id: Annotated[str, Header()],
    svix_timestamp: Annotated[str, Header()],
    svix_signature: Annotated[str, Header()],
) -> None:
    body = await request.body()
    if event := webhook.read(body, svix_id, svix_timestamp, svix_signature):
        await run_in_threadpool(_record, *event)


def _record(delivery_id: uuid.UUID | None, provider_id: str, event: str) -> None:
    with SessionLocal() as db:
        queue.record_event(db, delivery_id, provider_id, event)
