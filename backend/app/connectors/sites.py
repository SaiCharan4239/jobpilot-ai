"""Career pages without a platform interface: they are read like a visitor would.

The order is: links on the page, then the site map, then the page as a browser shows it. What a
site forbids in its robots.txt is not read, and a site that refuses automated tools is left alone.
"""

import gzip
import logging
import random
import re
import time
import zlib
from collections.abc import Collection
from urllib.parse import quote, urlencode, urljoin, urlsplit

from app.browser.page import BrowserError
from app.browser.render import Renderer, render
from app.connectors.base import Board, RawJob, Search, relevance
from app.connectors.http import (
    REFUSED,
    FetchError,
    allowed_by_robots,
    get_file,
    get_page,
    sitemaps_of,
)
from app.connectors.postings import (
    Listed,
    _identity,
    _site,
    best_group,
    group,
    job_links,
    next_page,
    place_in,
    read_posting,
    same_site,
)

log = logging.getLogger(__name__)
DETAILS_PER_RUN = 150
RENDERED_PER_RUN = 30  # postings that need a real browser, which is much slower
SECONDS = 300
NO_LIST = (
    "JobPilot opened this site but found no list of jobs it can read. Open the company's page "
    "with the open jobs in your browser and add that address."
)
PAGES = 25
SITEMAPS = 25
MAX_JOBS = 5000
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)", re.I)
_LANGUAGE = re.compile(r"[/_-](?!en)([a-z]{2})(-[a-z]{2})?[/_.-]", re.I)


def _sitemap(url: str) -> list[str]:
    if not allowed_by_robots(url):
        return []
    data = get_file(url, 50 * 1024 * 1024)
    if data[:2] == b"\x1f\x8b":
        try:
            data = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data, 50 * 1024 * 1024)
        except (zlib.error, gzip.BadGzipFile) as exc:
            raise FetchError("The site map could not be read.") from exc
    return [u.replace("&amp;", "&") for u in _LOC.findall(data.decode("utf-8", "replace"))]


def from_sitemaps(url: str) -> list[Listed]:
    """Postings that the site lists for search engines."""
    root = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    waiting = [s for s in sitemaps_of(url) if same_site(s, url)] or [f"{root}/sitemap.xml"]
    seen: set[str] = set()
    found: list[str] = []
    while waiting and len(seen) < SITEMAPS:
        # The ones about jobs first, and translations last.
        waiting.sort(
            key=lambda s: (
                not re.search(r"job|career|vacanc|position", s, re.I),
                bool(_LANGUAGE.search(s)),
            )
        )
        address = waiting.pop(0)
        if address in seen or not address.startswith("https:"):
            continue
        seen.add(address)
        try:
            entries = _sitemap(address)
        except FetchError:
            continue
        nested = [e for e in entries if re.search(r"\.xml(\.gz)?($|\?)", e)]
        waiting += [e for e in nested if same_site(e, url)]
        found += [e for e in entries if e not in set(nested) and same_site(e, url)]
        if len(found) > 200_000:
            break
    jobs = best_group(group(found))
    return [Listed(job_id, address) for job_id, address in jobs.items()]


def _merge(into: dict[str, Listed], items: list[Listed]) -> int:
    before = len(into)
    for item in items:
        into.setdefault(item.id, item)
    return len(into) - before


def listed_on(url: str) -> tuple[list[Listed], bool]:
    """All postings of a career page. The flag says that there are more than were read."""
    final, page = get_page(url)
    found: dict[str, Listed] = {}
    _merge(found, job_links(page, final))
    follow, more = next_page(page, final), False
    for _ in range(PAGES if found else 0):
        if not follow:
            break
        if not allowed_by_robots(follow):
            more = True
            break
        try:
            final, page = get_page(follow)
        except FetchError:
            more = True
            break
        if not _merge(found, job_links(page, final)):
            break
        follow = next_page(page, final)
    else:
        more = bool(found)
    templates = {t[0] for i in found.values() if (t := _identity(i.url))}
    if len(found) < 200 or more:
        extra = from_sitemaps(url)
        kinds = {t[0] for i in extra[:1] if (t := _identity(i.url))}
        if not found or kinds & templates:
            _merge(found, extra)
            more = more and not extra
    if len(found) < 3:
        shown = _in_browser(url)
        if len(shown) > len(found):
            _merge(found, shown)
    return list(found.values())[:MAX_JOBS], more or len(found) > MAX_JOBS


def _in_browser(url: str) -> list[Listed]:
    try:
        shown = render(url)
    except BrowserError as exc:
        log.info("The browser could not show a career page: %s", exc)
        return []
    return job_links(shown.html, shown.url)


class Site:
    """Any career page. The token is its address."""

    id = "site"
    label = "Company website"
    searches = True  # to read first what its followers look for

    def token_from_url(self, url: str) -> str | None:
        return None  # chosen by the caller, when no platform is found

    def board_url(self, token: str) -> str:
        return token

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        return self.search(token, with_details, [])

    def search(self, token: str, with_details: Collection[str], wanted: list[Search]) -> Board:
        items, more = listed_on(self.board_url(token))
        if not items:
            raise FetchError(NO_LIST)
        items.sort(key=lambda i: -relevance(f"{i.title} {i.url} {' '.join(i.near)}", wanted))
        board = read_details(items, with_details, more)
        board.name = _site(urlsplit(self.board_url(token)).hostname or "").split(".")[0].title()
        return board


def read_details(items: list[Listed], with_details: Collection[str], more: bool) -> Board:
    board = Board(jobs=[], partial=more, listed=[i.title for i in items if i.title])
    until = time.monotonic() + SECONDS
    left, shown_left, failures = DETAILS_PER_RUN, RENDERED_PER_RUN, 0
    with Renderer() as browser:
        for item in items:
            if item.id in with_details:
                board.unchanged.add(item.id)
                continue
            if left <= 0 or time.monotonic() > until:
                if item.title:  # known by name for now, and read in a later run
                    board.jobs.append(_bare(item))
                continue
            left -= 1
            try:
                final, page = get_page(item.url)
            except FetchError as exc:
                failures += 1
                if exc.status != 404:
                    if not board.jobs and (exc.status == REFUSED or failures >= 10):
                        raise
                    if item.title:
                        board.jobs.append(_bare(item))
                    else:
                        board.skipped += 1
                continue
            final = final if same_site(final, item.url) else item.url
            job = read_posting(page, item, final)
            if job is None and shown_left > 0:
                shown_left -= 1
                try:
                    job = read_posting(browser.render(final).html, item, final)
                except BrowserError as exc:
                    log.info("The browser could not show a posting: %s", exc)
            if job:
                board.jobs.append(job)
            elif item.title and item.near:
                board.jobs.append(_bare(item))
            else:
                board.skipped += 1
    if items and not board.jobs and not board.unchanged:
        raise FetchError(NO_LIST)
    return board


def _bare(item: Listed) -> RawJob:
    return RawJob(
        external_id=item.id,
        title=item.title or "",
        url=item.url,
        apply_url=item.url,
        places=place_in(
            [t for t in item.near if t != item.title], urlsplit(item.url).hostname or ""
        ),
    )


class ICims(Site):
    """Job pages on icims.com. The frame around the jobs is left out."""

    id = "icims"
    label = "iCIMS"

    def token_from_url(self, url: str) -> str | None:
        host = (urlsplit(url).hostname or "").lower()
        ours = re.fullmatch(r"[\w-]+\.icims\.com", host) and host.split(".")[0] not in (
            "www",
            "cdn02",
        )
        return host if ours else None

    def board_url(self, token: str) -> str:
        return f"https://{token}/jobs/search?ss=1&in_iframe=1"


class Google:
    """Google's own job site. It asks not to have its result pages paged through, so JobPilot
    reads the first page of a search for each role and country that its users look for."""

    id = "google"
    label = "Google Careers"
    searches = True
    BASE = "https://www.google.com/about/careers/applications/"
    SEARCHES = 40

    def token_from_url(self, url: str) -> str | None:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if host == "careers.google.com":
            return "google"
        ours = host in ("google.com", "www.google.com") and parts.path.startswith("/about/careers")
        return "google" if ours else None

    def board_url(self, token: str) -> str:
        return f"{self.BASE}jobs/results/"

    def fetch(self, token: str, with_details: Collection[str]) -> Board:
        return self.search(token, with_details, [])

    def search(self, token: str, with_details: Collection[str], wanted: list[Search]) -> Board:
        found: dict[str, Listed] = {}
        for search in wanted[: self.SEARCHES] or [Search("", "")]:
            query = {"q": search.role, "location": search.country, "sort_by": "date"}
            query = {k: v for k, v in query.items() if v}
            address = f"{self.board_url(token)}?{urlencode(query, quote_via=quote)}"
            final, page = get_page(address)
            _merge(found, job_links(page, urljoin(final, "/about/careers/applications/")))
        board = read_details(list(found.values()), with_details, more=True)
        board.name = "Google"
        # A posting that no search shows any more may just be older, so it is looked up.
        for job_id in random.sample(
            older := sorted(set(with_details) - set(found)), min(40, len(older))
        ):
            try:
                _, page = get_page(f"{self.BASE}jobs/results/{job_id}")
            except FetchError as exc:
                if exc.status == 404:
                    board.gone.add(job_id)
                continue
            if "Job not found" in page:
                board.gone.add(job_id)
        return board
