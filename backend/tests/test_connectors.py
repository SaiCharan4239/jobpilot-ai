import json
from decimal import Decimal

import httpx
import pytest

from app.connectors import CONNECTORS, http
from app.connectors.base import Place
from app.services.discovery import resolve
from app.services.discovery.describe import extract_details, html_to_text, level_of, role_words
from app.services.discovery.places import countries_of
from tests.ats import ASHBY_JOB, GREENHOUSE_JOB, LEVER_JOB, SMART_DETAIL, SMART_JOB


def test_ashby(ats):
    ats.ashby("northwind-pay", ASHBY_JOB, {**ASHBY_JOB, "isListed": False}, {"id": "broken"})
    board = CONNECTORS["ashby"].fetch("northwind-pay", set())
    assert len(board.jobs) == 1 and board.skipped == 1
    job = board.jobs[0]
    assert (job.workplace, job.employment) == ("hybrid", "full_time")
    assert job.salary.minimum == Decimal(80000) and job.salary.period == "year"
    assert [countries_of(p) for p in job.places] == [["DE"], ["GB"]]


def test_greenhouse(ats):
    ats.greenhouse("lumen", "Lumen Labs", GREENHOUSE_JOB)
    board = CONNECTORS["greenhouse"].fetch("lumen", set())
    job = board.jobs[0]
    assert board.name == "Lumen Labs"
    assert html_to_text(job.description_html) == "Analyse & explain"
    assert [countries_of(p) for p in job.places] == [["IN"], ["SG"]]


def test_lever(ats):
    ats.answers["https://api.lever.co/v0/postings/fjord"] = [LEVER_JOB]
    job = CONNECTORS["lever"].fetch("fjord", set()).jobs[0]
    assert (job.employment, job.workplace, job.salary.period) == ("internship", "onsite", "hour")
    assert [countries_of(p) for p in job.places] == [["CA"], ["FR"]]
    assert "## What you bring\n- Curiosity" in html_to_text(job.description_html)


def test_smartrecruiters_reads_details_only_when_needed(ats):
    url = "https://api.smartrecruiters.com/v1/companies/HarborCare/postings"
    ats.answers |= {url: {"totalFound": 1, "content": [SMART_JOB]}, f"{url}/s-1": SMART_DETAIL}
    connector = CONNECTORS["smartrecruiters"]
    board = connector.fetch("HarborCare", set())
    assert board.name == "Harbor Care" and board.jobs[0].description_html
    assert countries_of(board.jobs[0].places[0]) == ["NO"]
    ats.calls.clear()
    assert connector.fetch("HarborCare", {"s-1"}).jobs[0].description_html is None
    assert ats.calls == [url]


@pytest.mark.parametrize(
    ("url", "ats_id", "token"),
    [
        ("https://jobs.ashbyhq.com/northwind-pay/a-1", "ashby", "northwind-pay"),
        ("https://boards.greenhouse.io/embed/job_board?for=lumen", "greenhouse", "lumen"),
        ("https://job-boards.greenhouse.io/lumen/jobs/11", "greenhouse", "lumen"),
        ("https://jobs.lever.co/fjord", "lever", "fjord"),
        ("https://jobs.eu.lever.co/fjord", "lever_eu", "fjord"),
        ("https://careers.smartrecruiters.com/HarborCare", "smartrecruiters", "HarborCare"),
        ("https://big.wd3.myworkdayjobs.com/en-US/Ext/job/Oslo/Chef_R1", "workday", "big.wd3/Ext"),
        (
            "https://ab.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs",
            "oracle",
            "ab.fa.oraclecloud.com/CX_1",
        ),
        ("https://careers-harbor.icims.com/jobs/intro", "icims", "careers-harbor.icims.com"),
        ("https://careers.google.com/", "google", "google"),
    ],
)
def test_board_addresses(url, ats_id, token):
    assert resolve.from_url(url) == (ats_id, token)


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.lever.co.evil.example/fjord",
        "https://jobs.lever.co/..%2f..%2fadmin",
        "https://jobs.lever.co/",
        "https://evil.example/jobs.lever.co/fjord",
        "https://big.wd3.myworkdayjobs.com.evil.example/Ext",
        "https://google.com.evil.example/about/careers",
    ],
)
def test_lookalike_board_addresses_are_refused(url):
    assert all(c.token_from_url(url) is None for c in CONNECTORS.values())


def test_careers_page_leads_to_its_board(monkeypatch):
    pages = {
        "https://lumen.example/": '<a href="/careers">Careers</a>',
        "https://lumen.example/careers": '<script src="https://boards.greenhouse.io/embed/'
        'job_board/js?for=lumen&amp;b=1"></script>',
        "https://big.example/": '<a href="https://big.wd3.myworkdayjobs.com/en-US/x">Jobs</a>',
        "https://small.example/": '<a href="https://small.teamtailor.com/">Jobs</a>',
    }
    monkeypatch.setattr(resolve, "get_page", lambda url: (url, pages[url]))
    assert resolve.from_url("https://lumen.example/") == ("greenhouse", "lumen")
    assert resolve.from_url("https://big.example/") == ("workday", "big.wd3/x")
    assert resolve.from_url("https://small.example/") == (
        "site",
        "https://small.teamtailor.com/jobs",
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://localhost/",
        "https://redis:6379/",
        "https://example.com:8443/",
        "https://user:pw@example.com/",
        "https://metadata.google.internal/",
    ],
)
def test_private_addresses_are_never_requested(url):
    with pytest.raises(http.FetchError):
        http._get_once(url, 1000)


@pytest.mark.parametrize("address", ["10.0.0.5", "169.254.169.254", "::1", "100.64.0.1"])
def test_names_pointing_at_private_addresses_are_refused(monkeypatch, address):
    monkeypatch.setattr(http, "getproxies", dict)
    monkeypatch.setattr(http.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))])
    with pytest.raises(http.FetchError, match="not a public website"):
        http._get_once("https://innocent.example/", 1000)


def _serve(monkeypatch, handler):
    monkeypatch.setattr(http, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(http, "MIN_DELAY", 0)
    monkeypatch.setattr(http.time, "sleep", lambda _s: None)
    monkeypatch.setattr(http, "getproxies", lambda: {"https": "proxy"})


def test_redirects_are_checked_again(monkeypatch):
    _serve(
        monkeypatch,
        lambda r: (
            httpx.Response(404)
            if r.url.path == "/robots.txt"
            else httpx.Response(302, headers={"location": "https://169.254.169.254/latest"})
        ),
    )
    with pytest.raises(http.FetchError, match="not a public website"):
        http.get_page("https://innocent.example/")


def test_the_checked_address_is_the_one_used(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["host"], request.extensions))
        return httpx.Response(200, text="<p>Careers</p>")

    _serve(monkeypatch, handler)
    monkeypatch.setattr(http, "getproxies", dict)
    monkeypatch.setattr(
        http.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.215.14", 443))]
    )
    assert http.get_page("https://innocent.example/")[1] == "<p>Careers</p>"
    host, header, extensions = seen[-1]
    assert (host, header) == ("93.184.215.14", "innocent.example")
    assert extensions["sni_hostname"] == "innocent.example"


def test_robots_txt_is_respected(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, text="User-agent: *\nDisallow: /careers")

    _serve(monkeypatch, handler)
    with pytest.raises(http.FetchError, match="asks automated tools"):
        http.get_page("https://innocent.example/careers")
    assert seen == ["/robots.txt"]


def test_rate_limited_requests_wait_and_retry(monkeypatch):
    answers = [
        httpx.Response(429, headers={"retry-after": "1"}),
        httpx.Response(200, text=json.dumps({"jobs": []})),
    ]
    _serve(monkeypatch, lambda _r: answers.pop(0))
    assert http.get_json("https://api.example.com/x") == {"jobs": []}


def test_oversized_answers_are_cut_off(monkeypatch):
    _serve(monkeypatch, lambda _r: httpx.Response(200, content=b"x" * 2000))
    monkeypatch.setattr(http, "MAX_API_BYTES", 1000)
    with pytest.raises(http.FetchError, match="too large"):
        http.get_json("https://api.example.com/x")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("San Francisco, CA", ["US"]),
        ("Munich, DE", ["DE"]),
        ("Wilmington, DE", ["US"]),
        ("Bangalore, IN", ["IN"]),
        ("Perth, WA", ["AU"]),
        ("Hyderabad, Telangana", ["IN"]),
        ("Atlanta, Georgia", ["US"]),
        ("Tbilisi, Georgia", ["GE"]),
        ("London or Paris", ["GB", "FR"]),
        ("Remote - US", ["US"]),
        ("Remote in the US", ["US"]),
        ("Remote, North America", ["US", "CA"]),
        ("NYC", ["US"]),
        ("Barcelona", ["ES"]),
        ("Cambridge", []),  # England or Massachusetts: not known
        ("Remote", []),
        ("", []),
    ],
)
def test_countries(text, expected):
    assert countries_of(Place(text)) == expected


def test_description_details():
    text = html_to_text(ASHBY_JOB["descriptionHtml"])
    assert "alert" not in text and "<" not in text
    found = extract_details(text)
    assert found.required == [
        "5+ years of experience with Python",
        "Bachelor's degree or similar",
    ]
    assert found.preferred == ["Kafka"]
    assert found.min_years == 5
    assert found.education == "Bachelor's degree or similar"
    assert extract_details("We have 10 years of history.\n- Fun office").min_years is None


def test_levels_and_roles():
    assert level_of("Sr. Back-End Engineer") == "senior"
    assert level_of("Internal Tools Engineer") is None
    assert level_of("Senior Product Manager") == "senior"
    assert level_of("Engineering Manager, Payments") == "lead"
    assert level_of("Software Engineer II") == "mid"
    assert role_words("Senior Back-end Engineer") == ["backend", "engineer"]
