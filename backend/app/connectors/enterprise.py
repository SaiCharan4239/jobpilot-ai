"""Platforms of large employers, read through the public interface of their own job pages."""

import html
import random
import re
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from app.connectors.base import (
    Board,
    Place,
    RawJob,
    Search,
    api_base,
    employment_type,
    parse_time,
    relevance,
)
from app.connectors.http import FetchError, get_json

DETAILS_PER_RUN = 150


def _day(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=UTC)
    except ValueError:
        return None


class Workday:
    """`nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite`: a tenant and one of its sites.

    The list has no descriptions, so each new posting needs one more request. Later runs read
    what one run leaves over. Workday lists at most 2,000 jobs without a search, newest first.
    """

    id = "workday"
    label = "Workday"
    PAGE = 20
    LIMIT = 2000
    searches = True
    _host = re.compile(r"^([\w-]+)\.(wd\d+)\.myworkdayjobs(-impl)?\.com$")
    _language = re.compile(r"^[a-z]{2}-[A-Z]{2}$")

    def token_from_url(self, url: str) -> str | None:
        parts = urlsplit(url)
        host = self._host.match((parts.hostname or "").lower())
        path = [p for p in parts.path.split("/") if p and not self._language.match(p)]
        if path[:2] == ["wday", "cxs"]:
            path = path[3:]
        if not host or not path or not re.fullmatch(r"[\w-]{1,80}", path[0]) or path[0] == "wday":
            return None
        return f"{host[1]}.{host[2]}/{path[0]}"

    def _parts(self, token: str) -> tuple[str, str, str]:
        match = re.fullmatch(r"([\w-]+)\.(wd\d+)/([\w-]+)", token)
        if not match:
            raise ValueError("Invalid board identifier")
        return match[1], match[2], match[3]

    def board_url(self, token: str) -> str:
        tenant, center, site = self._parts(token)
        return f"https://{tenant}.{center}.myworkdayjobs.com/{site}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        return self.search(token, with_details, [])

    def _list(self, api: str, text: str, limit: int) -> tuple[list[dict[str, Any]], int]:
        items: list[dict[str, Any]] = []
        total = 0
        while True:
            question = {
                "appliedFacets": {},
                "limit": self.PAGE,
                "offset": len(items),
                "searchText": text,
            }
            try:
                page = get_json(f"{api}/jobs", body=question)
            except FetchError as exc:
                if exc.status == 429 and items:  # asked to slow down: keep what there is
                    return items, max(total, self.LIMIT)
                raise
            found = page.get("jobPostings") if isinstance(page, dict) else None
            if not isinstance(found, list):
                raise FetchError("The job platform sent an unexpected answer.")
            total = max(total, page.get("total") or 0)  # later pages say 0
            items += found
            if not found or len(items) >= min(total, limit):
                return items, total

    def search(self, token: str, with_details: Collection[str], wanted: list[Search]) -> Board:
        tenant, center, site = self._parts(token)
        base = api_base(self.id, f"https://{tenant}.{center}.myworkdayjobs.com")
        api = f"{base}/wday/cxs/{tenant}/{site}"
        items, total = self._list(api, "", self.LIMIT)
        board = Board(jobs=[], partial=total >= self.LIMIT, name=tenant.title())
        try:
            if board.partial:
                # Older jobs are not on the list, so look for what the followers want.
                for role in sorted({s.role for s in wanted if s.role})[:10]:
                    items += self._list(api, role, 3 * self.PAGE)[0]
        except FetchError:
            pass
        unique = {
            item["externalPath"].rsplit("/", 1)[-1]: item
            for item in items
            if isinstance(item, dict) and item.get("externalPath") and item.get("title")
        }
        ranked = sorted(
            unique.items(),
            key=lambda i: -relevance(f"{i[1]['title']} {i[1].get('locationsText')}", wanted),
        )
        left = DETAILS_PER_RUN
        for job_id, item in ranked:
            board.listed.append(item["title"])
            if job_id in with_details:
                board.unchanged.add(job_id)
                continue
            detail: dict[str, Any] = {}
            if left > 0:
                left -= 1
                try:
                    answer = get_json(f"{api}{item['externalPath']}")
                    detail = answer.get("jobPostingInfo") or {}
                except FetchError as exc:
                    if exc.status == 404:
                        continue  # taken down since the list was read
                    left = 0  # the rest is read next time
            board.jobs.append(self._convert(self.board_url(token), item, detail))
        if board.partial:
            board.gone = self._gone(api, sorted(set(with_details) - set(unique)))
        return board

    def _gone(self, api: str, missing: list[str]) -> set[str]:
        """Of the stored jobs that fell off the list, those a search does not find any more."""
        gone = set()
        for job_id in random.sample(missing, min(20, len(missing))):
            number = re.sub(r"-\d+$", "", job_id.rsplit("_", 1)[-1])
            try:
                found, _ = self._list(api, number, self.PAGE)
            except FetchError:
                break
            if not any(str(i.get("externalPath", "")).endswith(job_id) for i in found):
                gone.add(job_id)
        return gone

    @staticmethod
    def _convert(site: str, item: dict[str, Any], detail: dict[str, Any]) -> RawJob:
        country = (detail.get("country") or {}).get("descriptor")
        names = [detail.get("location"), *(detail.get("additionalLocations") or [])]
        places = [Place(n, country if i == 0 else None) for i, n in enumerate(names) if n]
        text = item.get("locationsText") or ""
        if not places and text and not re.match(r"\d+ ", text):  # "6 Locations"
            places = [Place(text)]
        url = f"{site}{item['externalPath']}"
        remote = str(detail.get("remoteType") or item.get("remoteType") or "").lower()
        return RawJob(
            external_id=item["externalPath"].rsplit("/", 1)[-1],
            title=item["title"],
            url=url,
            apply_url=f"{url}/apply",
            places=places,
            description_html=detail.get("jobDescription") or None,
            workplace="hybrid"
            if "hybrid" in remote or "flex" in remote
            else "remote"
            if "remote" in remote and "not" not in remote
            else None,
            employment=employment_type(detail.get("timeType")),
            posted_at=_day(detail.get("startDate")),
        )


class Oracle:
    """https://docs.oracle.com/en/cloud/saas/human-resources/farws/ (Recruiting CE)"""

    id = "oracle"
    label = "Oracle Recruiting"
    PAGE = 100
    LIMIT = 10_000
    _workplaces = {
        "ORA_REMOTE": "remote",
        "ORA_HYBRID": "hybrid",
        "ORA_ON_SITE": "onsite",
        "ORA_ONSITE": "onsite",
    }

    def token_from_url(self, url: str) -> str | None:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        site = re.search(r"/sites/([\w-]{1,60})", parts.path) or re.search(
            r"siteNumber=([\w-]{1,60})", url
        )
        return (
            f"{host}/{site[1]}"
            if re.fullmatch(r"[\w.-]+\.oraclecloud\.com", host) and site
            else None
        )

    def _parts(self, token: str) -> tuple[str, str]:
        match = re.fullmatch(r"([\w.-]+\.oraclecloud\.com)/([\w-]+)", token)
        if not match:
            raise ValueError("Invalid board identifier")
        return match[1], match[2]

    def board_url(self, token: str) -> str:
        host, site = self._parts(token)
        return f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        host, site = self._parts(token)
        api = f"{api_base(self.id, f'https://{host}')}/hcmRestApi/resources/latest"
        items: list[dict[str, Any]] = []
        while True:
            answer = get_json(
                f"{api}/recruitingCEJobRequisitions",
                {
                    "onlyData": "true",
                    "expand": "requisitionList.secondaryLocations",
                    "finder": f"findReqs;siteNumber={site},limit={self.PAGE},"
                    f"offset={len(items)},sortBy=POSTING_DATES_DESC",
                },
            )
            result = (answer.get("items") or [None])[0] if isinstance(answer, dict) else None
            if not isinstance(result, dict):
                raise FetchError("The job platform sent an unexpected answer.")
            found = result.get("requisitionList") or []
            items += found
            if not found or len(items) >= min(result.get("TotalJobsCount") or 0, self.LIMIT):
                break
        board = Board(jobs=[])
        left = DETAILS_PER_RUN
        for item in items:
            if not item.get("Id") or not item.get("Title"):
                board.skipped += 1
                continue
            job_id = str(item["Id"])
            if job_id in with_details:
                board.unchanged.add(job_id)
                continue
            detail: dict[str, Any] = {}
            if left > 0:
                left -= 1
                try:
                    answer = get_json(
                        f"{api}/recruitingCEJobRequisitionDetails",
                        {
                            "expand": "all",
                            "onlyData": "true",
                            "finder": f'ById;Id="{job_id}",siteNumber={site}',
                        },
                    )
                    detail = (answer.get("items") or [{}])[0]
                except FetchError:
                    detail = {}  # read again next time
            board.jobs.append(self._convert(self.board_url(token), item, detail))
        return board

    def _convert(self, site: str, item: dict[str, Any], detail: dict[str, Any]) -> RawJob:
        places = [Place(item.get("PrimaryLocation") or "", item.get("PrimaryLocationCountry"))]
        for other in item.get("secondaryLocations") or []:
            places.append(Place(other.get("Name") or "", other.get("CountryCode")))
        parts = [
            ("", detail.get("ExternalDescriptionStr")),
            ("Responsibilities", detail.get("ExternalResponsibilitiesStr")),
            ("Qualifications", detail.get("ExternalQualificationsStr")),
            ("", detail.get("CorporateDescriptionStr")),
        ]
        body = "".join(
            (f"<h3>{html.escape(title)}</h3>" if title else "") + text
            for title, text in parts
            if text
        )
        url = f"{site}/job/{item['Id']}"
        return RawJob(
            external_id=str(item["Id"]),
            title=item["Title"],
            url=url,
            apply_url=f"{url}/apply/email",
            places=places,
            description_html=body or None,
            department=item.get("JobFamily") or item.get("JobFunction"),
            workplace=self._workplaces.get(item.get("WorkplaceTypeCode") or ""),
            employment=employment_type(detail.get("JobSchedule") or item.get("JobSchedule")),
            posted_at=parse_time(detail.get("ExternalPostedStartDate"))
            or _day(item.get("PostedDate")),
        )
