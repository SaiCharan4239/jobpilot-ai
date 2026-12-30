"""How the search goes: numbers from the user's own applications, and the jobs that are open now."""

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Subquery, and_, case, func, select
from sqlalchemy.orm import Session

from app.models import (
    Application,
    ApplicationEvent,
    Job,
    JobMatch,
    User,
    UserCompany,
    UserPreferences,
)
from app.schemas.analytics import (
    AnalyticsOut,
    GroupResults,
    JobGroup,
    JobNumbers,
    MonthOut,
    Period,
    Results,
    ScoreBand,
)
from app.schemas.applying import TrackerFilters
from app.services.applying.tracking import tracker
from app.services.automation.times import zone
from app.services.discovery.describe import role_words, title_key

STEPS = ("applied", "assessment", "interview", "offer")
MOST_MONTHS = 24
MOST_GROUPS = 100


@dataclass
class Sent:
    company: str
    title: str
    countries: list[str]
    day: date
    reached: set[str] = field(default_factory=set)
    replied_on: date | None = None

    @property
    def replied(self) -> bool:
        return bool(self.reached & {"assessment", "interview", "offer", "rejected"})

    @property
    def interviewed(self) -> bool:
        return bool(self.reached & {"interview", "offer"})


def _replay(sent: Sent, events: list[tuple[str, date | None]]) -> None:
    """Which stages an application went through.

    A step back, such as from an offer to an interview, corrects a mistake, so the later stage
    does not count. The same goes for a rejection that did not stay.
    """
    for kind, day in events:
        if kind in STEPS:
            ahead = STEPS[STEPS.index(kind) + 1 :]
            sent.reached -= {*ahead, "rejected", "withdrawn"}
        sent.reached.add(kind)
        if not sent.replied:
            sent.replied_on = None
        elif sent.replied_on is None:
            sent.replied_on = day


def _applications(db: Session, user_id: uuid.UUID, since: datetime | None, tz: ZoneInfo):
    where = [Application.user_id == user_id, Application.stage.is_not(None)]
    if since:
        where.append(Application.submitted_at >= since)
    found: dict[uuid.UUID, Sent] = {}
    created: dict[uuid.UUID, datetime] = {}
    for row in db.execute(
        select(
            Application.id,
            Application.company,
            Application.title,
            Application.countries,
            Application.submitted_at,
            Application.created_at,
        ).where(*where)
    ):
        day = row.submitted_at.astimezone(tz).date()
        found[row.id] = Sent(row.company, row.title, row.countries, day)
        created[row.id] = row.created_at
    events: dict[uuid.UUID, list[tuple[str, date | None]]] = defaultdict(list)
    for e in db.execute(
        select(
            ApplicationEvent.application_id,
            ApplicationEvent.kind,
            ApplicationEvent.happened_on,
            ApplicationEvent.created_at,
        )
        .join(Application, Application.id == ApplicationEvent.application_id)
        .where(*where, ApplicationEvent.kind.in_((*STEPS, "rejected", "withdrawn")))
        .order_by(ApplicationEvent.created_at)
    ):
        day = e.happened_on
        # Entered together with the application, so nobody said when it happened.
        together = e.created_at - created[e.application_id] < timedelta(seconds=5)
        if day is None and not together:
            day = e.created_at.astimezone(tz).date()
        events[e.application_id].append((e.kind, day))
    for id_, sent in found.items():
        _replay(sent, events[id_])
    return list(found.values())


def _results(group: list[Sent]) -> dict[str, int]:
    return {
        "sent": len(group),
        "replied": sum(a.replied for a in group),
        "interviewed": sum(a.interviewed for a in group),
        "offers": sum("offer" in a.reached for a in group),
    }


def _groups(sent: list[Sent], keys: Callable[[Sent], list[str | None]]) -> list[GroupResults]:
    """Largest first. Names that differ only in case are one group; what has no name is last."""
    found: dict[str | None, list[Sent]] = defaultdict(list)
    names: dict[str | None, str | None] = {None: None}
    for a in sent:
        for name in dict.fromkeys(keys(a)) or [None]:
            key = name.casefold() if name else None
            names.setdefault(key, name)
            found[key].append(a)
    order = sorted(found, key=lambda k: (k is None, -len(found[k]), k or ""))
    return [GroupResults(name=names[k], **_results(found[k])) for k in order[:MOST_GROUPS]]


def _role_of(roles: list[str]) -> Callable[[Sent], list[str | None]]:
    # The most specific role first, so "Data Platform Engineer" wins over "Platform Engineer".
    wanted = sorted(((r, role_words(r)) for r in roles), key=lambda r: -len(r[1]))

    def find(a: Sent) -> list[str | None]:
        title = title_key(a.title)
        fits = (role for role, words in wanted if all(f" {w} " in title for w in words))
        return [next(fits, None)]

    return find


def _month(day: date, back: int = 0) -> date:
    n = day.year * 12 + day.month - 1 - back
    return date(n // 12, n % 12 + 1, 1)


def _months(sent: list[Sent], first: date, today: date) -> list[MonthOut]:
    count = Counter(_month(a.day) for a in sent)
    n = (today.year - first.year) * 12 + today.month - first.month
    return [
        MonthOut(month=f"{m:%Y-%m}", sent=count[m])
        for m in (_month(today, back) for back in range(n, -1, -1))
    ]


def _job_groups(db: Session, rows: Subquery, name: ColumnElement[str]) -> list[JobGroup]:
    c = rows.c
    strong = and_(c.score >= 70, c.eligibility != "not_eligible")
    query = (
        select(
            name.label("name"),
            func.count().label("open"),
            func.count(case((strong, 1))).label("strong"),
            func.count(case((c.sponsorship == "confirmed", 1))).label("confirmed"),
            func.count(case((c.sponsorship == "likely", 1))).label("likely"),
        )
        .group_by(name)
        .order_by(func.count().desc(), name)
        .limit(MOST_GROUPS)
    )
    return [JobGroup(**row._mapping) for row in db.execute(query)]


def _jobs(db: Session, user_id: uuid.UUID) -> JobNumbers:
    # A job without a match is one that was not compared yet.
    rows = (
        select(
            Job.countries,
            UserCompany.name.label("company"),
            JobMatch.score,
            JobMatch.eligibility,
            JobMatch.sponsorship,
        )
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .outerjoin(JobMatch, and_(JobMatch.job_id == Job.id, JobMatch.user_id == user_id))
        .where(
            UserCompany.user_id == user_id, Job.closed_at.is_(None), Job.duplicate_of_id.is_(None)
        )
        .subquery()
    )
    c = rows.c
    score, sponsorship = c.score, func.coalesce(c.sponsorship, "not_compared")
    band = case((score >= 90, 9), else_=func.floor(score / 10))
    scores = {b: n for b, n in db.execute(select(band, func.count()).group_by(band))}
    kinds = {k: n for k, n in db.execute(select(sponsorship, func.count()).group_by(sponsorship))}
    # One row for each country of a job.
    by_country = select(rows, func.unnest(c.countries).label("country")).subquery()
    return JobNumbers(
        open=sum(kinds.values()),
        scores=[
            ScoreBand(
                lowest=i * 10, highest=100 if i == 9 else i * 10 + 9, jobs=int(scores.get(i, 0))
            )
            for i in range(10)
        ],
        not_scored=int(scores.get(None, 0)),
        sponsorship=kinds,
        countries=_job_groups(db, by_country, by_country.c.country),
        companies=_job_groups(db, rows, c.company),
    )


def overview(db: Session, user_id: uuid.UUID, period: Period) -> AnalyticsOut:
    tz = zone(db.get_one(User, user_id).timezone)
    today = datetime.now(UTC).astimezone(tz).date()
    first = {"3m": _month(today, 2), "12m": _month(today, 11), "all": None}[period]
    since = datetime(first.year, first.month, 1, tzinfo=tz) if first else None
    sent = _applications(db, user_id, since, tz)
    if first is None:
        oldest = min((a.day for a in sent), default=today)
        first = max(_month(oldest), _month(today, MOST_MONTHS - 1))
    prefs = db.scalar(select(UserPreferences).where(UserPreferences.user_id == user_id))
    waits = [max(0, (a.replied_on - a.day).days) for a in sent if a.replied_on]
    return AnalyticsOut(
        period=period,
        results=Results(**_results(sent)),
        rejected=sum("rejected" in a.reached for a in sent),
        median_days_to_reply=median(waits) if waits else None,
        months=_months(sent, first, today),
        companies=_groups(sent, lambda a: [a.company]),
        countries=_groups(sent, lambda a: list(a.countries)),
        roles=_groups(sent, _role_of(prefs.target_roles if prefs else [])),
        states=tracker(db, user_id, TrackerFilters(page_size=1)).counts,
        jobs=_jobs(db, user_id),
    )
