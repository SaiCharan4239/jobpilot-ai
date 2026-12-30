from typing import Literal

from app.schemas.common import Strict

Period = Literal["3m", "12m", "all"]


class Results(Strict):
    """What became of the applications that were sent."""

    sent: int
    replied: int  # the company answered, also with a rejection
    interviewed: int  # reached an interview or an offer
    offers: int


class GroupResults(Results):
    name: str | None  # nothing: not stated, or none of the target roles


class MonthOut(Strict):
    month: str  # such as 2026-05
    sent: int


class ScoreBand(Strict):
    lowest: int
    highest: int
    jobs: int


class JobGroup(Strict):
    name: str
    open: int
    strong: int
    confirmed: int
    likely: int


class JobNumbers(Strict):
    """Jobs at the companies that the user follows, as of now."""

    open: int
    scores: list[ScoreBand]
    not_scored: int
    sponsorship: dict[str, int]
    countries: list[JobGroup]
    companies: list[JobGroup]


class AnalyticsOut(Strict):
    period: Period
    results: Results
    rejected: int
    median_days_to_reply: float | None
    months: list[MonthOut]
    companies: list[GroupResults]
    countries: list[GroupResults]
    roles: list[GroupResults]
    states: dict[str, int]  # every application and shortlisted job by where it stands now
    jobs: JobNumbers
