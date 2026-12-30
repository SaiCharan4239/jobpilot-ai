"""Synthetic job platform answers, in the documented shape. Every company here is invented."""

from app.browser.page import BrowserError
from app.browser.render import Rendered
from app.connectors.http import FetchError

ASHBY_JOB = {
    "id": "a-1",
    "title": "Senior Backend Engineer",
    "department": "Engineering",
    "employmentType": "FullTime",
    "location": "Berlin",
    "address": {"postalAddress": {"addressCountry": "Germany"}},
    "secondaryLocations": [
        {"location": "London", "address": {"postalAddress": {"addressCountry": "United Kingdom"}}}
    ],
    "publishedAt": "2026-12-01T09:00:00.000+00:00",
    "isListed": True,
    "workplaceType": "Hybrid",
    "jobUrl": "https://jobs.ashbyhq.com/northwind-pay/a-1",
    "applyUrl": "https://jobs.ashbyhq.com/northwind-pay/a-1/application",
    "descriptionHtml": "<p>Build payments.</p><h2>Requirements</h2><ul><li><p>5+ years of "
    "experience with Python</p></li><li>Bachelor's degree or similar</li></ul>"
    "<p><strong>Nice to have</strong></p><ul><li>Kafka</li></ul><script>alert(1)</script>",
    "compensation": {
        "summaryComponents": [
            {
                "compensationType": "Salary",
                "interval": "1 YEAR",
                "currencyCode": "EUR",
                "minValue": 80000,
                "maxValue": 100000,
            },
            {"compensationType": "EquityPercentage", "interval": "NONE"},
        ]
    },
}


def ashby_job(job_id: str, **changes) -> dict:
    return {**ASHBY_JOB, "id": job_id, "descriptionHtml": f"<p>Role {job_id}</p>", **changes}


GREENHOUSE_JOB = {
    "id": 11,
    "title": "Data Analyst",
    "location": {"name": "Bengaluru, India; Remote - Singapore"},
    "absolute_url": "https://job-boards.greenhouse.io/lumen/jobs/11",
    "first_published": "2026-12-02T10:00:00-05:00",
    "departments": [{"name": "Data"}],
    "content": "&lt;p&gt;Analyse &amp;amp; explain&lt;/p&gt;",
}
LEVER_JOB = {
    "id": "l-1",
    "text": "Intern, Platform",
    "categories": {
        "location": "Toronto",
        "allLocations": ["Toronto", "Paris, France"],
        "commitment": "Intern",
        "team": "Platform",
    },
    "country": "CA",
    "createdAt": 1796000000000,
    "description": "<div>Hello</div>",
    "lists": [{"text": "What you bring", "content": "<li>Curiosity</li>"}],
    "hostedUrl": "https://jobs.lever.co/fjord/l-1",
    "applyUrl": "https://jobs.lever.co/fjord/l-1/apply",
    "workplaceType": "on-site",
    "salaryRange": {"min": 20, "max": 25, "currency": "CAD", "interval": "per-hour-wage"},
}
SMART_JOB = {
    "id": "s-1",
    "name": "Nurse",
    "company": {"name": "Harbor Care"},
    "releasedDate": "2026-12-03T10:00:00.000Z",
    "location": {"city": "Oslo", "country": "no", "remote": False},
    "typeOfEmployment": {"label": "Part-time"},
}
SMART_DETAIL = {
    "postingUrl": "https://jobs.smartrecruiters.com/HarborCare/s-1",
    "applyUrl": "https://jobs.smartrecruiters.com/HarborCare/s-1?apply",
    "jobAd": {"sections": {"qualifications": {"title": "Qualifications", "text": "<li>Care</li>"}}},
}


class FakeAts:
    """Stands in for `get_json`. Unknown addresses answer 404, like the real platforms."""

    def __init__(self) -> None:
        self.answers: dict[str, object] = {}
        self.calls: list[str] = []
        self.pages: dict[str, object] = {}  # address to HTML, or to a status
        self.shown: dict[str, str] = {}  # what a browser shows there

    def page(self, url: str, _limit: int, _seconds: int = 30) -> tuple[int, str | None, bytes]:
        self.calls.append(url)
        found = self.pages.get(url, 404)
        if isinstance(found, int):
            return found, None, b""
        return (200, None, found) if isinstance(found, bytes) else (200, None, str(found).encode())

    def render(self, url: str) -> Rendered:
        if url not in self.shown:
            raise BrowserError("The application page could not be opened.")
        return Rendered(url, self.shown[url], [])

    def ashby(self, token: str, *jobs: dict) -> None:
        self.answers[f"https://api.ashbyhq.com/posting-api/job-board/{token}"] = {
            "jobs": list(jobs)
        }

    def greenhouse(self, token: str, name: str, *jobs: dict) -> None:
        base = f"https://boards-api.greenhouse.io/v1/boards/{token}"
        self.answers |= {base: {"name": name}, f"{base}/jobs": {"jobs": list(jobs)}}

    def __call__(self, url: str, params: dict | None = None, body: dict | None = None) -> object:
        self.calls.append(url)
        answer = self.answers.get(url)
        if callable(answer):
            answer = answer(params or body or {})
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            if "smartrecruiters" in url:
                return {"totalFound": 0, "content": []}
            raise FetchError("This job board does not exist.", 404)
        return answer
