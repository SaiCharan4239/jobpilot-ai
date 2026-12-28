"""Connectors for platforms with a documented public API."""

import html
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from app.connectors.base import (
    TOKEN,
    Board,
    Place,
    RawJob,
    api_base,
    employment_type,
    parse_time,
    segment,
    to_salary,
)
from app.connectors.http import FetchError, get_json

RESERVED = {"embed", "api", "robots.txt", "static", "assets", "favicon.ico", "jobs", "search"}


def _path_token(url: str, hosts: set[str]) -> str | None:
    parts = urlsplit(url)
    if (parts.hostname or "").lower() not in hosts:
        return None
    first = unquote(parts.path.strip("/").split("/")[0])
    return first if TOKEN.match(first) and first.lower() not in RESERVED else None


def _collect(items: Any, convert: Callable[[dict[str, Any]], RawJob | None]) -> Board:
    """Convert postings one by one, so a malformed one does not lose the rest."""
    if not isinstance(items, list):
        raise FetchError("The job platform sent an unexpected answer.")
    board = Board(jobs=[])
    for item in items:
        try:
            job = convert(item)
        except (KeyError, TypeError, ValueError, AttributeError):
            board.skipped += 1
            continue
        if job:
            board.jobs.append(job)
    return board


class Greenhouse:
    """https://docs.greenhouse.io/job-board.html"""

    id = "greenhouse"
    label = "Greenhouse"
    _hosts = {
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "boards.eu.greenhouse.io",
        "job-boards.eu.greenhouse.io",
    }

    def token_from_url(self, url: str) -> str | None:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if host in self._hosts and parts.path.startswith("/embed/"):
            token = parse_qs(parts.query).get("for", [""])[0]
            return token if TOKEN.match(token) else None
        if host == "boards-api.greenhouse.io":
            match = re.match(r"/v1/boards/([^/]+)", parts.path)
            return match.group(1) if match and TOKEN.match(match.group(1)) else None
        return _path_token(url, self._hosts)

    def board_url(self, token: str) -> str:
        return f"https://job-boards.greenhouse.io/{segment(token)}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        base = f"{api_base(self.id, 'https://boards-api.greenhouse.io')}/v1/boards/{segment(token)}"
        name = get_json(base).get("name")
        board = _collect(get_json(f"{base}/jobs", {"content": "true"}).get("jobs"), self._convert)
        board.name = name
        return board

    @staticmethod
    def _convert(item: dict[str, Any]) -> RawJob:
        location = (item.get("location") or {}).get("name") or ""
        departments = [d.get("name") for d in item.get("departments") or [] if d.get("name")]
        return RawJob(
            external_id=str(item["id"]),
            title=item["title"],
            url=item["absolute_url"],
            apply_url=item["absolute_url"],
            # Several places are usually written as "Berlin, Germany; London, UK"
            places=[Place(p.strip()) for p in re.split(r"[;|]", location) if p.strip()],
            description_html=html.unescape(item.get("content") or ""),
            department=departments[0] if departments else None,
            workplace="remote" if re.search(r"\bremote\b", location, re.I) else None,
            posted_at=parse_time(item.get("first_published")),
        )


class Lever:
    """https://github.com/lever/postings-api"""

    id = "lever"
    label = "Lever"
    _host = "jobs.lever.co"
    _api = "https://api.lever.co"
    _workplaces = {"on-site": "onsite", "onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}
    _periods = {
        "per-year-salary": "year",
        "per-month-salary": "month",
        "semi-month-salary": None,
        "per-week-salary": "week",
        "per-day-wage": "day",
        "per-hour-wage": "hour",
    }

    def token_from_url(self, url: str) -> str | None:
        return _path_token(url, {self._host})

    def board_url(self, token: str) -> str:
        return f"https://{self._host}/{segment(token)}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        url = f"{api_base(self.id, self._api)}/v0/postings/{segment(token)}"
        items: list[Any] = []
        while True:
            page = get_json(url, {"mode": "json", "skip": len(items), "limit": 100})
            if not isinstance(page, list):
                raise FetchError("The job platform sent an unexpected answer.")
            items += page
            if len(page) < 100 or len(items) >= 10_000:
                break
        return _collect(items, self._convert)

    def _convert(self, item: dict[str, Any]) -> RawJob:
        categories = item.get("categories") or {}
        names = categories.get("allLocations") or [categories.get("location")]
        main = categories.get("location")
        places = [Place(n, item.get("country") if n == main else None) for n in names if n]
        parts = [item.get("description") or ""]
        for section in item.get("lists") or []:
            heading = html.escape(section.get("text") or "")
            parts.append(f"<h3>{heading}</h3><ul>{section.get('content') or ''}</ul>")
        parts.append(item.get("additional") or "")
        pay = item.get("salaryRange") or {}
        created = item.get("createdAt")
        return RawJob(
            external_id=str(item["id"]),
            title=item["text"],
            url=item["hostedUrl"],
            apply_url=item.get("applyUrl") or item["hostedUrl"],
            places=places or ([Place("", item["country"])] if item.get("country") else []),
            description_html="".join(parts),
            department=categories.get("department") or categories.get("team"),
            workplace=self._workplaces.get(str(item.get("workplaceType")).lower()),
            employment=employment_type(categories.get("commitment")),
            salary=to_salary(
                pay.get("min"),
                pay.get("max"),
                pay.get("currency"),
                self._periods.get(pay.get("interval")),
            ),
            posted_at=_from_millis(created),
        )


class LeverEU(Lever):
    id = "lever_eu"
    label = "Lever (EU)"
    _host = "jobs.eu.lever.co"
    _api = "https://api.eu.lever.co"


def _from_millis(value: Any) -> datetime | None:
    if not isinstance(value, int | float) or not 0 < value < 4e12:
        return None
    return datetime.fromtimestamp(value / 1000, UTC)


class Ashby:
    """https://developers.ashbyhq.com/docs/public-job-posting-api"""

    id = "ashby"
    label = "Ashby"
    _workplaces = {"OnSite": "onsite", "Remote": "remote", "Hybrid": "hybrid"}
    _periods = {
        "1 YEAR": "year",
        "1 MONTH": "month",
        "1 WEEK": "week",
        "1 DAY": "day",
        "1 HOUR": "hour",
    }

    def token_from_url(self, url: str) -> str | None:
        return _path_token(url, {"jobs.ashbyhq.com"})

    def board_url(self, token: str) -> str:
        return f"https://jobs.ashbyhq.com/{segment(token)}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        base = api_base(self.id, "https://api.ashbyhq.com")
        data = get_json(
            f"{base}/posting-api/job-board/{segment(token)}", {"includeCompensation": "true"}
        )
        return _collect(data.get("jobs"), self._convert)

    def _convert(self, item: dict[str, Any]) -> RawJob | None:
        if item.get("isListed") is False:
            return None  # the employer asked for these not to be listed

        def place(source: dict[str, Any]) -> Place:
            address = (source.get("address") or {}).get("postalAddress") or {}
            return Place(source.get("location") or "", address.get("addressCountry") or None)

        pay = [
            c
            for c in (item.get("compensation") or {}).get("summaryComponents") or []
            if c.get("compensationType") == "Salary"
        ]
        first = pay[0] if len(pay) == 1 else {}  # several currencies cannot be shown as one range
        return RawJob(
            external_id=str(item["id"]),
            title=item["title"],
            url=item["jobUrl"],
            apply_url=item.get("applyUrl") or item["jobUrl"],
            places=[place(item), *(place(s) for s in item.get("secondaryLocations") or [])],
            description_html=item.get("descriptionHtml") or "",
            department=item.get("department") or item.get("team"),
            workplace=self._workplaces.get(item.get("workplaceType") or ""),
            employment=employment_type(item.get("employmentType")),
            salary=to_salary(
                first.get("minValue"),
                first.get("maxValue"),
                first.get("currencyCode"),
                self._periods.get(first.get("interval") or ""),
            ),
            posted_at=parse_time(item.get("publishedAt")),
        )


class SmartRecruiters:
    """https://developers.smartrecruiters.com/docs/posting-api

    The list has no descriptions, so each new posting needs one more request. A run reads at
    most DETAILS_PER_RUN of them, and later runs read the rest.
    """

    id = "smartrecruiters"
    label = "SmartRecruiters"
    DETAILS_PER_RUN = 200

    def token_from_url(self, url: str) -> str | None:
        return _path_token(url, {"careers.smartrecruiters.com", "jobs.smartrecruiters.com"})

    def board_url(self, token: str) -> str:
        return f"https://careers.smartrecruiters.com/{segment(token)}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        base = api_base(self.id, "https://api.smartrecruiters.com")
        url = f"{base}/v1/companies/{segment(token)}/postings"
        items: list[Any] = []
        while True:
            page = get_json(url, {"limit": 100, "offset": len(items)})
            content = page.get("content")
            if not isinstance(content, list):
                raise FetchError("The job platform sent an unexpected answer.")
            items += content
            if not content or len(items) >= min(page.get("totalFound") or 0, 10_000):
                break
        if not items:
            # Unknown companies get an empty list instead of an error.
            return Board(jobs=[])

        details_left = self.DETAILS_PER_RUN

        def convert(item: dict[str, Any]) -> RawJob:
            nonlocal details_left
            job_id = str(item["id"])
            detail: dict[str, Any] = {}
            if job_id not in with_details and details_left > 0:
                details_left -= 1
                try:
                    detail = get_json(f"{url}/{segment(job_id)}")
                except FetchError:
                    detail = {}  # read again next time
            return self._convert(token, item, detail)

        board = _collect(items, convert)
        board.name = next((i["company"]["name"] for i in items if i.get("company")), None)
        return board

    def _convert(self, token: str, item: dict[str, Any], detail: dict[str, Any]) -> RawJob:
        where = item.get("location") or {}
        text = ", ".join(p for p in (where.get("city"), where.get("region")) if p)
        sections = (detail.get("jobAd") or {}).get("sections") or {}
        body = "".join(
            f"<h3>{html.escape(s.get('title') or '')}</h3>{s.get('text') or ''}"
            for key in (
                "companyDescription",
                "jobDescription",
                "qualifications",
                "additionalInformation",
            )
            if (s := sections.get(key)) and s.get("text")
        )
        url = detail.get("postingUrl") or (
            f"https://jobs.smartrecruiters.com/{segment(token)}/{segment(str(item['id']))}"
        )
        workplace = "hybrid" if where.get("hybrid") else "remote" if where.get("remote") else None
        return RawJob(
            external_id=str(item["id"]),
            title=item["name"],
            url=url,
            apply_url=detail.get("applyUrl") or url,
            places=[Place(text, where.get("country"))],
            description_html=body or None,
            department=(item.get("department") or {}).get("label"),
            workplace=workplace,
            employment=employment_type((item.get("typeOfEmployment") or {}).get("label")),
            posted_at=parse_time(item.get("releasedDate")),
        )
