"""What every job platform connector provides.

To add a platform: write a class with these members and list it in `connectors/__init__.py`.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from urllib.parse import quote

from app.core.config import get_settings

TOKEN = re.compile(r"^[\w.\- ]{1,100}$", re.ASCII)


@dataclass
class Place:
    """A location as the platform gave it. `country` is a name or an ISO code, if stated."""

    text: str
    country: str | None = None


@dataclass
class Salary:
    minimum: Decimal | None
    maximum: Decimal | None
    currency: str
    period: str  # year, month, week, day or hour


@dataclass
class RawJob:
    external_id: str
    title: str
    url: str
    apply_url: str
    places: list[Place] = field(default_factory=list)
    # None means the details were not read this time, and what is stored should be kept.
    description_html: str | None = None
    department: str | None = None
    workplace: str | None = None  # remote, hybrid or onsite
    employment: str | None = None  # full_time, part_time, contract, temporary or internship
    salary: Salary | None = None
    posted_at: datetime | None = None


@dataclass
class Board:
    jobs: list[RawJob]
    name: str | None = None  # the company's name, if the platform states it
    skipped: int = 0  # postings that were malformed


class Connector(Protocol):
    id: str
    label: str

    def token_from_url(self, url: str) -> str | None:
        """Board identifier in an address on this platform, or None if it is not one."""

    def board_url(self, token: str) -> str:
        """Public page listing the jobs."""

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        """All open jobs. `with_details` holds ids whose description is already stored."""


def api_base(connector_id: str, default: str) -> str:
    return get_settings().ats_api_overrides.get(connector_id, default)


def segment(token: str) -> str:
    if not TOKEN.match(token) or set(token) <= {"."}:
        raise ValueError("Invalid board identifier")
    return quote(token, safe="")


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def to_salary(low: Any, high: Any, currency: Any, period: str | None) -> Salary | None:
    def number(value: Any) -> Decimal | None:
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            return None
        return amount if amount.is_finite() and 0 < amount < 10**12 else None

    minimum, maximum = number(low), number(high)
    if (minimum is None and maximum is None) or not period:
        return None
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    return Salary(minimum, maximum, currency, period)


def employment_type(label: Any) -> str | None:
    """Map a free-text label such as "Full-time" or "Permanent, part time"."""
    text = re.sub(r"[^a-z]", "", str(label or "").lower())
    for key, words in (
        ("internship", ("intern", "trainee", "workingstudent", "werkstudent")),
        ("part_time", ("parttime",)),
        ("temporary", ("temporary", "seasonal", "fixedterm")),
        ("contract", ("contract", "freelance")),
        ("full_time", ("fulltime", "permanent", "regular")),
    ):
        if any(word in text for word in words):
            return key
    return None
