import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from app.schemas.common import Country, Strict, Tags
from app.services.automation.times import valid_timezone

Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Weekday = Annotated[int, Field(ge=0, le=6)]
Timezone = Annotated[str, StringConstraints(max_length=64), AfterValidator(valid_timezone)]
EVERY_DAY = list(range(7))


def _minutes(value: str) -> int:
    return int(value[:2]) * 60 + int(value[3:])


class ScheduleIn(Strict):
    """Times are local times of the user. Weekdays count from Monday, which is 0."""

    frequency: Literal["daily", "twice_daily", "weekly", "custom"]
    times: Annotated[list[Time], Field(min_length=1, max_length=4)]
    weekdays: Annotated[list[Weekday], Field(max_length=7)] = EVERY_DAY
    enabled: bool = True
    company_ids: Annotated[list[uuid.UUID], Field(max_length=500)] = []
    target_roles: Annotated[Tags, Field(max_length=20)] = []
    target_countries: Annotated[list[Country], Field(max_length=50)] = []
    min_score: Annotated[int, Field(ge=0, le=100)] = 70

    @model_validator(mode="after")
    def _fit_frequency(self) -> "ScheduleIn":
        self.times = sorted(set(self.times))
        self.weekdays = sorted(set(self.weekdays))
        self.company_ids = list(dict.fromkeys(self.company_ids))
        self.target_countries = list(dict.fromkeys(self.target_countries))
        if self.frequency in ("daily", "twice_daily"):
            self.weekdays = EVERY_DAY
        elif not self.weekdays:
            raise ValueError("Choose at least one day")
        expected = {"daily": 1, "twice_daily": 2, "weekly": 1}.get(self.frequency)
        if expected and len(self.times) != expected:
            raise ValueError(f"Choose {expected} different time{'s' if expected > 1 else ''}")
        if self.frequency == "weekly" and len(self.weekdays) != 1:
            raise ValueError("Choose one day of the week")
        for a, b in zip(self.times, self.times[1:], strict=False):
            if _minutes(b) - _minutes(a) < 60:
                raise ValueError("Leave at least an hour between two searches")
        return self


class ScheduleOut(Strict):
    id: uuid.UUID
    frequency: Literal["daily", "twice_daily", "weekly", "custom"]
    times: list[str]
    weekdays: list[int]
    enabled: bool
    company_ids: list[uuid.UUID]
    target_roles: list[str]
    target_countries: list[str]
    min_score: int
    next_run_at: datetime | None
    last_run_at: datetime | None


class AutomationOut(Strict):
    timezone: str | None
    # The switch in the job preferences that stops all automatic searches.
    paused: bool
    connected_companies: int
    # Whether the background service has been heard from in the last minutes.
    worker_running: bool
    schedules: list[ScheduleOut]


class TimezoneIn(Strict):
    timezone: Timezone
    # True when the browser reports it. That never replaces a choice of the user.
    detected: bool = False


class NotificationOut(Strict):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    link: str
    created_at: datetime
    read_at: datetime | None


class NotificationPage(Strict):
    items: list[NotificationOut]
    total: int
    unread: int


class MarkRead(Strict):
    """No ids: all of them."""

    ids: Annotated[list[uuid.UUID], Field(max_length=200)] | None = None


class EmailSettings(Strict):
    digest_enabled: bool
    paused: bool
    frequency: Literal["daily", "weekly", "custom"]
    time: Time
    weekdays: Annotated[list[Weekday], Field(max_length=7)]
    min_score: Annotated[int, Field(ge=0, le=100)]
    include_sponsorship: bool
    include_resumes: bool
    include_applications: bool
    include_profile: bool
    alert_matches: bool
    alert_sponsorship: bool
    alert_resumes: bool
    alert_applications: bool
    include_reminders: bool
    alert_submissions: bool
    alert_reminders: bool

    @model_validator(mode="after")
    def _fit_frequency(self) -> "EmailSettings":
        self.weekdays = sorted(set(self.weekdays))
        if self.frequency == "daily":
            self.weekdays = EVERY_DAY
        elif not self.weekdays:
            raise ValueError("Choose at least one day")
        elif self.frequency == "weekly" and len(self.weekdays) != 1:
            raise ValueError("Choose one day of the week")
        return self


class DeliveryOut(Strict):
    id: uuid.UUID
    kind: Literal["digest", "preview", "alert"]
    subject: str
    status: Literal["queued", "sending", "sent", "delivered", "bounced", "failed", "cancelled"]
    attempts: int
    error: str | None
    created_at: datetime
    sent_at: datetime | None
    next_attempt_at: datetime | None


class EmailOverview(Strict):
    address: str
    timezone: str | None
    settings: EmailSettings
    next_digest_at: datetime | None
    last_digest_at: datetime | None
    last_email_at: datetime | None
    undeliverable_at: datetime | None
    # False when the provider does not report whether an email arrived.
    tracks_delivery: bool
    deliveries: list[DeliveryOut]
    failed_last_30_days: int


class Unsubscribe(Strict):
    token: Annotated[str, StringConstraints(max_length=500)]
    stop: Literal["digest", "alerts", "all"]
