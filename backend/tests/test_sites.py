"""Career pages without a public interface. Every company and job here is invented."""

import gzip
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from sqlalchemy import select

from app.browser import guard
from app.browser.page import BrowserError
from app.browser.render import Renderer
from app.connectors import CONNECTORS, http
from app.connectors.base import Search
from app.connectors.http import FetchError
from app.connectors.postings import Listed, job_links, read_posting
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Job
from app.services.discovery import resolve
from app.services.discovery.companies import by_website
from tests.test_discovery import follow, titles

TEXT = (
    "<p>You will cook for our guests and lead a small team in the evening.</p>"
    "<h2>Requirements</h2><ul><li>3 years of experience in a professional kitchen</li>"
    "<li>Skills in planning and calm under pressure</li></ul>"
    "<p>In this role you order the ingredients, talk to the farmers we work with and teach the "
    "apprentices. Our kitchen is open five days a week, and nobody works more than forty hours.</p>"
)
HOME = "https://www.ferngate.example"
LIST = f"{HOME}/careers/positions/"


def listing(*jobs: tuple[str, str, str], more: str = "") -> str:
    cards = "".join(
        f'<div class="card"><h3>{title}</h3><span>{place}</span><span>Hybrid</span>'
        f'<a href="/careers/positions/{n}/">View role</a>'
        f'<a href="/careers/positions/{n}/?tab=apply">Apply now</a></div>'
        for n, title, place in jobs
    )
    menu = '<nav><a href="/about">About</a><a href="/careers/teams">Teams</a></nav>'
    return f"<html><body>{menu}<main>{cards}</main>{more}</body></html>"


def posting(title: str, text: str = TEXT) -> str:
    return (
        f"<html><head><title>{title} | Ferngate Careers</title></head><body><nav>Menu</nav>"
        f"<main><h1>{title}</h1><div>{text}</div></main><footer>Ferngate</footer></body></html>"
    )


def fill(ats, *jobs: tuple[str, str, str]) -> None:
    ats.pages[LIST] = listing(*jobs)
    for n, title, _ in jobs:
        ats.pages[f"{LIST}{n}/"] = posting(title)


JOBS = (
    ("10001", "Head Chef", "Tallinn, Estonia"),
    ("10002", "Waiter", "Berlin, Germany"),
    ("10003", "Baker", "Vilnius, Lithuania"),
)


def test_a_company_website_is_read_like_a_job_board(client, ats, monkeypatch):
    monkeypatch.setattr(get_settings(), "discovery_min_interval_minutes", 0)
    ats.pages[f"{HOME}/"] = '<a href="/careers/positions/">Open positions</a>'
    fill(ats, *JOBS)
    company = follow(client, "Ferngate", f"{HOME}/")
    assert (company["status"], company["open_jobs"]) == ("connected", 3)
    assert company["sources"][0]["platform"] == "Company website"
    assert company["sources"][0]["url"] == LIST
    chef = client.get("/api/jobs", params={"q": "chef"}).json()["items"][0]
    job = client.get(f"/api/jobs/{chef['id']}").json()
    assert job["locations"] == ["Tallinn, Estonia"] and job["workplace"] == "hybrid"
    assert job["url"] == f"{LIST}10001/"
    assert job["required"][0] == "3 years of experience in a professional kitchen"
    assert "Menu" not in job["description"]

    # Known postings are not read again, and one that disappears is closed.
    ats.calls.clear()
    fill(ats, *JOBS[1:], ("10004", "Barista", "Oslo, Norway"))
    client.post("/api/discovery-runs")
    assert f"{LIST}10002/" not in ats.calls and f"{LIST}10004/" in ats.calls
    assert sorted(titles(client)) == ["Baker", "Barista", "Waiter"]


def test_what_followers_look_for_is_read_first(ats, monkeypatch):
    monkeypatch.setattr("app.connectors.sites.DETAILS_PER_RUN", 1)
    fill(ats, *JOBS)
    board = CONNECTORS["site"].search(LIST, set(), [Search("Pastry baker", "Lithuania")])
    assert [j.title for j in board.jobs if j.description_html] == ["Baker"]
    assert len(board.jobs) == 3  # the others by name, until a later run


def test_following_pages_and_the_site_map(ats):
    ats.pages[LIST] = listing(JOBS[0], more='<a rel="next" href="?page=2">2</a>')
    ats.pages[f"{LIST}?page=2"] = listing(JOBS[1])
    ats.pages[f"{LIST}10001/"], ats.pages[f"{LIST}10002/"] = posting("Head Chef"), posting("Waiter")
    ats.pages[f"{HOME}/robots.txt"] = f"Sitemap: {HOME}/maps.xml"
    ats.pages[f"{HOME}/maps.xml"] = f"<sitemapindex><loc>{HOME}/jobs.xml.gz</loc></sitemapindex>"
    ats.pages[f"{HOME}/jobs.xml.gz"] = gzip.compress(
        f"<loc>{LIST}10003/</loc><loc>{HOME}/news/10009/</loc>".encode()
    )
    ats.pages[f"{LIST}10003/"] = posting("Baker")
    board = CONNECTORS["site"].fetch(LIST, set())
    assert sorted(j.title for j in board.jobs) == ["Baker", "Head Chef", "Waiter"]
    assert not board.partial


def test_robots_rules_with_wildcards(ats):
    ats.pages[f"{HOME}/robots.txt"] = (
        "User-agent: *\nDisallow: /*?page=\nDisallow: /private\nAllow: /private/jobs$\n"
        "User-agent: OtherBot\nDisallow: /"
    )
    allowed = {p: http.allowed_by_robots(f"{HOME}{p}") for p in (
        "/jobs", "/jobs?page=2", "/private", "/private/jobs", "/private/jobs/1"
    )}  # fmt: skip
    assert list(allowed.values()) == [True, False, False, True, False]

    # The next page is off limits, so jobs that are not seen stay open.
    ats.pages[LIST] = listing(*JOBS, more='<a rel="next" href="?page=2">2</a>')
    for n, title, _ in JOBS:
        ats.pages[f"{LIST}{n}/"] = posting(title)
    assert CONNECTORS["site"].fetch(LIST, set()).partial
    assert f"{LIST}?page=2" not in ats.calls


def test_pages_made_by_scripts_are_opened_in_a_browser(ats):
    ats.pages[f"{HOME}/careers"] = "<div id=root></div>"
    ats.shown[f"{HOME}/careers"] = listing(*JOBS)
    for n, title, _ in JOBS:
        ats.pages[f"{LIST}{n}/"] = "<div id=root></div>"
        ats.shown[f"{LIST}{n}/"] = posting(title)
    assert resolve.from_url(f"{HOME}/careers") == ("site", f"{HOME}/careers")
    board = CONNECTORS["site"].fetch(f"{HOME}/careers", set())
    assert all(j.description_html for j in board.jobs) and len(board.jobs) == 3


STRUCTURED = {
    "@context": "https://schema.org",
    "@graph": [
        {
            "@type": "JobPosting",
            "title": "Night &amp; Day Nurse",
            "description": "&lt;p&gt;Care for people&lt;/p&gt;",
            "datePosted": "2026-12-01T00:00:00+00:00",
            "employmentType": ["PART_TIME"],
            "jobLocation": {
                "address": {"addressLocality": "Cork", "addressCountry": {"name": "Ireland"}}
            },
            "baseSalary": {
                "currency": "EUR",
                "value": {"minValue": 30, "maxValue": 40, "unitText": "HOUR"},
            },
        }
    ],
}


def test_structured_data_is_preferred():
    page = f'<script type="application/ld+json">{json.dumps(STRUCTURED)}</script><h1>Other</h1>'
    job = read_posting(page, Listed("1", LIST), LIST)
    assert (job.title, job.employment) == ("Night & Day Nurse", "part_time")
    assert job.description_html == "<p>Care for people</p>"
    assert (job.places[0].text, job.places[0].country) == ("Cork", "Ireland")
    assert (job.salary.period, int(job.salary.maximum)) == ("hour", 40)
    page = (
        '<div itemscope itemtype="http://schema.org/JobPosting"><h1 itemprop="title">Cook</h1>'
        '<div itemprop="description"><p>Cook</p></div><span itemprop="jobLocation">'
        '<meta itemprop="addressLocality" content="Oslo"></span></div>'
    )
    job = read_posting(page, Listed("1", LIST), LIST)
    assert (job.title, job.places[0].text) == ("Cook", "Oslo")


def test_a_description_that_only_scripts_show():
    size = f"{len(TEXT.encode()):x}"
    chunks = [json.dumps([1, f"1:null\n2a:T{size},"]), json.dumps([1, f'{TEXT}2b:"x"'])]
    scripts = "".join(
        f"<script>self.__next_f.push({c.replace('[1, ', '[1,')})</script>" for c in chunks
    )
    job = read_posting(f"<h1>Head Chef</h1>{scripts}", Listed("1", LIST, "Head Chef"), LIST)
    assert job.description_html == TEXT


def test_what_is_not_a_job_is_left_out():
    page = (
        '<a href="/careers/teams">Teams</a><a href="/careers/benefits-and-pay">Benefits</a>'
        '<a href="/blog/10001-party">Party</a><a href="https://other.example/jobs/10002">Ad</a>'
    )
    assert [i.url for i in job_links(page, LIST)] in ([], [f"{HOME}/careers/benefits-and-pay"])
    assert read_posting("<h1>About us</h1><p>We make tables.</p>", Listed("1", LIST), LIST) is None


def test_workday(ats):
    api = "https://big.wd3.myworkdayjobs.com/wday/cxs/big/Ext"
    path = "/job/Oslo/Chef_R1"
    ats.answers[f"{api}/jobs"] = lambda body: {
        "total": 1 if not body["offset"] else 0,
        "jobPostings": [{"title": "Chef", "externalPath": path, "locationsText": "Oslo"}],
    }
    ats.answers[f"{api}{path}"] = {
        "jobPostingInfo": {
            "jobDescription": "<p>Cook</p>",
            "location": "Oslo",
            "country": {"descriptor": "Norway"},
            "timeType": "Full time",
            "startDate": "2026-12-01",
        }
    }
    board = CONNECTORS["workday"].fetch("big.wd3/Ext", set())
    job = board.jobs[0]
    assert (job.external_id, job.employment, job.places[0].country) == (
        "Chef_R1", "full_time", "Norway",
    )  # fmt: skip
    assert job.url == "https://big.wd3.myworkdayjobs.com/Ext/job/Oslo/Chef_R1"
    assert not board.partial
    again = CONNECTORS["workday"].fetch("big.wd3/Ext", {"Chef_R1"})
    assert again.unchanged == {"Chef_R1"} and not again.jobs


def test_workday_lists_only_its_newest_jobs(ats, monkeypatch):
    monkeypatch.setattr(CONNECTORS["workday"], "LIMIT", 1)
    api = "https://big.wd3.myworkdayjobs.com/wday/cxs/big/Ext"
    found = {"": "New_R1", "Baker": "Baker_R2", "R3": "Old_R3"}
    ats.answers[f"{api}/jobs"] = lambda body: {
        "total": 1,
        "jobPostings": [{"title": i, "externalPath": f"/job/{i}"}]
        if (i := found.get(body["searchText"]))
        else [],
    }
    board = CONNECTORS["workday"].search(
        "big.wd3/Ext", {"Old_R3", "Gone_R4"}, [Search("Baker", "")]
    )
    assert board.partial and {j.external_id for j in board.jobs} == set()
    ats.answers |= {f"{api}/job/{i}": {"jobPostingInfo": {}} for i in found.values()}
    board = CONNECTORS["workday"].search(
        "big.wd3/Ext", {"Old_R3", "Gone_R4"}, [Search("Baker", "")]
    )
    assert {j.external_id for j in board.jobs} == {"New_R1", "Baker_R2"}
    assert board.gone == {"Gone_R4"}


def test_oracle(ats):
    api = "https://ab.fa.oraclecloud.com/hcmRestApi/resources/latest"
    ats.answers[f"{api}/recruitingCEJobRequisitions"] = {
        "items": [
            {
                "TotalJobsCount": 1,
                "requisitionList": [
                    {"Id": "7", "Title": "Cook", "PrimaryLocation": "Oslo, Norway",
                     "PrimaryLocationCountry": "NO", "PostedDate": "2026-12-01"}
                ],
            }
        ]
    }  # fmt: skip
    ats.answers[f"{api}/recruitingCEJobRequisitionDetails"] = {
        "items": [{"ExternalDescriptionStr": "<p>Cook</p>", "JobSchedule": "Full time"}]
    }
    job = CONNECTORS["oracle"].fetch("ab.fa.oraclecloud.com/CX_1", set()).jobs[0]
    assert (job.title, job.employment, job.places[0].country) == ("Cook", "full_time", "NO")
    assert "<p>Cook</p>" in job.description_html


def test_google_is_searched_and_never_paged(ats):
    base = "https://www.google.com/about/careers/applications/jobs/results/"
    ats.pages[f"{base}?q=Chef&location=Germany&sort_by=date"] = (
        '<ul><li><h3>Chef</h3><span>Munich, Germany</span><a href="jobs/results/'
        '900001-chef?q=Chef">Learn more</a></li></ul><a rel="next" href="?page=2">Next</a>'
    )
    ats.pages[f"{base}900001-chef"] = posting("Chef")
    ats.pages[f"{base}900002"] = posting("Older")
    ats.pages[f"{base}900003"] = "<h1>Jobs search</h1><p>Job not found.</p>"
    board = CONNECTORS["google"].search("google", {"900002", "900003"}, [Search("Chef", "Germany")])
    assert [(j.external_id, j.places[0].text) for j in board.jobs] == [
        ("900001", "Munich, Germany")
    ]
    assert board.partial and board.gone == {"900003"}
    assert not [c for c in ats.calls if "page=" in c]


def wikidata(ats, *items: dict) -> None:
    def answer(question: dict) -> dict:
        if question["action"] == "wbsearchentities":
            return {"search": [{"id": str(i)} for i in range(len(items))]}
        return {"entities": {str(i): item for i, item in enumerate(items)}}

    ats.answers["https://www.wikidata.org/w/api.php"] = answer


def entity(name: str, url: str, company: bool = True) -> dict:
    claim = [{"rank": "normal", "mainsnak": {"datavalue": {"value": url}}}]
    return {
        "labels": {"en": {"value": name}},
        "claims": {"P856": claim} | ({"P452": claim} if company else {}),
    }


def test_a_company_is_found_by_its_name(client, ats):
    fill(ats, *JOBS)
    ats.pages[f"{HOME}/"] = '<a href="/careers/positions/">Jobs</a>'
    wikidata(
        ats,
        entity("Ferngate", "https://film.example/", company=False),
        entity("Ferngate Hill", "https://hill.example/"),
        entity("Ferngate", f"{HOME}/"),
    )
    company = follow(client, "Ferngate")
    assert company["status"] == "choose"
    option = company["candidates"][0]
    assert len(company["candidates"]) == 1
    assert (option["ats"], option["token"], option["open_jobs"]) == ("site", LIST, 3)
    assert option["sample_titles"] == ["Head Chef", "Waiter", "Baker"]
    pick = {"ats": option["ats"], "token": option["token"]}
    r = client.post(f"/api/companies/{company['id']}/choose", json=pick)
    assert r.status_code == 202, r.text
    assert len(titles(client)) == 3
    with SessionLocal() as db:
        assert all(db.scalars(select(Job.description)))


def test_a_likely_address_is_tried_when_nobody_knows_the_company(ats):
    ats.pages["https://ferngate.com/"] = '<a href="https://jobs.lever.co/fern">Jobs</a>'
    ats.answers["https://api.lever.co/v0/postings/fern"] = []
    assert by_website("Ferngate", set()) == []  # a board without jobs is no help
    fill(ats, *JOBS)
    ats.pages["https://ferngate.com/"] = f'<a href="{LIST}">Careers</a>'
    assert [f.token for f in by_website("Ferngate", set())] == [LIST]


def test_job_portals_are_not_followed(ats):
    ats.pages[f"{HOME}/"] = '<a href="https://www.linkedin.com/company/x/jobs">Jobs</a>'
    with pytest.raises(FetchError, match="found no list"):
        resolve.from_url(f"{HOME}/")
    assert not [c for c in ats.calls if "linkedin" in c]


@pytest.fixture
def local_site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"<body><script>fetch('/jobs.json').then(() => document.body.innerHTML = "
                b"'<a href=/jobs/10001>Head Chef</a>')</script></body>"
            )

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.mark.skipif(not get_settings().browser_path, reason="BROWSER_PATH is not set")
def test_the_real_browser(local_site):
    with Renderer() as browser:
        shown = browser.render(local_site)
        assert "/jobs/10001" in shown.html and f"{local_site}jobs.json" in shown.requested
        with pytest.raises(BrowserError):
            browser.render("https://ferngate.example/")  # tests never leave this machine


def test_the_browser_reaches_public_addresses_only(monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    refused = ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1", "224.0.0.1"]
    assert not any(guard._allowed(a) for a in refused)
    assert guard._allowed("93.184.215.14")
    monkeypatch.setattr(guard.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.5",))])
    assert guard._connect("innocent.example", 443) is None
    assert guard._connect("innocent.example", 5432) is None
