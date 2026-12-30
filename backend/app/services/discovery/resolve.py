"""Find the job board of a company, from an address or from its name."""

import html
import re
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app.browser.page import BrowserError
from app.browser.render import render
from app.connectors import BY_NAME, CONNECTORS
from app.connectors.base import TOKEN, Board, api_base
from app.connectors.http import REFUSED, FetchError, get_json, get_page
from app.connectors.postings import job_links, same_site
from app.connectors.sites import NO_LIST, from_sitemaps

_URL = re.compile(r"(?:https?:)?//[^\s\"'<>\\)]+", re.I)
_CAREER_LINK = re.compile(
    r"career|jobs|join[- ]us|work[- ]with[- ]us|vacanc|open(ing|[- ]role)", re.I
)
_SUFFIX = re.compile(
    r"\b(inc|llc|ltd|limited|gmbh|ag|se|sa|sas|bv|b\.v\.|plc|corp|corporation|co|company|"
    r"pvt|private|group|holdings?|technologies|labs?)\b\.?",
    re.I,
)


@dataclass
class Found:
    ats: str
    token: str
    board: Board


# Platforms that show a plain list of jobs at a fixed address, which is read like any website.
_HOSTED = (
    (
        re.compile(r"https?://apply\.workable\.com/(?!api/|j/)([\w-]+)"),
        "https://apply.workable.com/{}/",
    ),
    (
        re.compile(r"https?://([\w-]+(?:\.\w{2})?)\.teamtailor\.com"),
        "https://{}.teamtailor.com/jobs",
    ),
    (re.compile(r"https?://([\w-]+\.jobs\.personio\.\w+)"), "https://{}/"),
    (re.compile(r"https?://([\w-]+)\.recruitee\.com"), "https://{}.recruitee.com/"),
    (
        re.compile(r"https?://([\w-]+)\.bamboohr\.com/(?:careers|jobs)"),
        "https://{}.bamboohr.com/careers",
    ),
    (re.compile(r"https?://([\w-]+)\.breezy\.hr"), "https://{}.breezy.hr/"),
    (
        re.compile(r"https?://jobs\.jobvite\.com/(?:careers/)?([\w-]+)"),
        "https://jobs.jobvite.com/{}/jobs",
    ),
)
_NOT_A_CUSTOMER = {"www", "app", "api", "cdn", "assets", "support", "help", "career", "scripts"}
# Sites whose terms do not allow this, or that list the jobs of every company.
_ELSEWHERE = re.compile(
    r"(^|\.)(linkedin|indeed|glassdoor|facebook|instagram|twitter|x|youtube|tiktok|xing|"
    r"stepstone|monster|naukri|seek|welcometothejungle|wellfound|ycombinator)\.[\w.]+$"
)


def _platform_of(url: str) -> tuple[str, str] | None:
    for connector in CONNECTORS.values():
        if token := connector.token_from_url(url):
            return connector.id, token
    for pattern, address in _HOSTED:
        if (hit := pattern.match(url)) and hit[1].lower() not in _NOT_A_CUSTOMER:
            return "site", address.format(hit[1])
    return None


def _scan(page: str, base: str) -> tuple[str, str] | None:
    """Look for a board in a page's links, scripts and embeds."""
    text = html.unescape(page).replace("\\/", "/").replace("\\u002F", "/")
    return _first_platform([urljoin(base, u) for u in _URL.findall(text)], base)


def _first_platform(addresses: list[str], base: str) -> tuple[str, str] | None:
    for address in addresses:
        try:
            hit = _platform_of(address)
        except ValueError:
            continue
        # Google's own pages are linked from everywhere, but they are not that company's jobs.
        if hit and (hit[0] != "google" or same_site(address, base)):
            return hit
    return None


def _career_links(page: str, base: str) -> list[str]:
    soup = BeautifulSoup(page, "html.parser")
    found: dict[str, int] = {}
    for link in soup.find_all("a", href=True):
        try:
            url = urljoin(base, str(link["href"])).split("#")[0]
            host = urlsplit(url).hostname or ""
        except ValueError:
            continue
        text = link.get_text(" ")
        if url == base or not url.startswith("https:") or _ELSEWHERE.search(host):
            continue
        # Some companies keep their careers on a site of its own, so the text has to say so.
        ours = same_site(url, base)
        if _CAREER_LINK.search(text if not ours else f"{text} {url}"):
            wanted = bool(
                re.search(r"job|vacanc|opening|position|role|search", f"{text} {url}", re.I)
            )
            found[url] = max(found.get(url, 0), 2 * wanted + ours)
    return sorted(found, key=lambda u: -found[u])[:4]


def from_url(url: str) -> tuple[str, str]:
    """Platform and board identifier for a careers page or company website.

    A page without a known platform is read as a website, if it lists jobs.
    """
    if hit := _platform_of(url):
        return hit
    waiting, seen = [url], []
    listing: tuple[int, str] = (0, "")
    refusal: FetchError | None = None
    while waiting and len(seen) < 8:
        address = waiting.pop(0)
        if address in seen:
            continue
        seen.append(address)
        try:
            final, page = get_page(address)
        except FetchError as exc:
            if address == url:
                raise
            refusal = refusal or (exc if exc.status == REFUSED else None)
            continue
        if hit := _platform_of(final) or _scan(page, final):
            return hit
        listing = max(listing, (len(job_links(page, final)), final), key=lambda x: x[0])
        if len(seen) <= 4 and listing[0] < 10:
            waiting += [u for u in _career_links(page, final) if u not in waiting]
    if listing[0] >= 3:
        return "site", listing[1]
    # The likeliest page as a browser shows it, then what the site lists for search engines.
    likely = next((u for u in seen if _CAREER_LINK.search(u)), url)
    try:
        shown = render(likely)
    except BrowserError:
        shown = None
    if shown:
        if hit := _first_platform([shown.url, *shown.requested], url) or _scan(
            shown.html, shown.url
        ):
            return hit
        listing = max(
            listing, (len(job_links(shown.html, shown.url)), shown.url), key=lambda x: x[0]
        )
    if listing[0]:
        return "site", listing[1]
    if from_sitemaps(likely):
        return "site", likely
    raise refusal or FetchError(NO_LIST)


def same_name(a: str | None, b: str) -> bool:
    def key(name: str) -> str:
        text = unicodedata.normalize("NFKD", _SUFFIX.sub(" ", name)).casefold()
        return "".join(c for c in text if c.isalnum())

    return bool(a) and bool(key(b)) and key(a or "") == key(b)


def name_tokens(name: str) -> list[str]:
    """Identifiers companies usually choose: `Acme Pay GmbH` to acmepay, acme-pay, AcmePay."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("&", " and ")
    options: list[str] = []
    for variant in (text, _SUFFIX.sub(" ", text)):
        words = re.findall(r"[A-Za-z0-9]+", variant)
        if words:
            options += ["".join(words).lower(), "-".join(words).lower()]
    return [t for t in dict.fromkeys(options) if TOKEN.match(t)][:3]


def from_name(name: str) -> list[Found]:
    """Boards that exist under likely identifiers. The caller decides if one is certain."""
    found: list[Found] = []
    reached = False
    last_error: FetchError | None = None
    for connector in (CONNECTORS[i] for i in BY_NAME):
        for token in name_tokens(name):
            try:
                board = connector.fetch(token, _Everything())
            except FetchError as exc:
                if exc.status == 404:
                    reached = True
                else:
                    last_error = exc
                continue
            reached = True
            if board.jobs or board.name:
                found.append(Found(connector.id, token, board))
                break
    if not reached and last_error:
        raise last_error
    return found


# Homes that do not lead to the jobs by a link.
_KNOWN = {"google.com": ("google", "google"), "about.google": ("google", "google")}


def _wikidata(**question: str) -> dict:
    api = f"{api_base('wikidata', 'https://www.wikidata.org')}/w/api.php"
    for pause in (2, 0):
        answer = get_json(api, {"format": "json", "formatversion": "2", **question})
        if isinstance(answer, dict) and "error" not in answer:
            return answer
        time.sleep(pause)
    raise FetchError("Wikidata did not answer.")


def _websites(name: str) -> list[str]:
    """Official job pages and websites of companies with this name, from Wikidata."""
    hits = _wikidata(action="wbsearchentities", search=name, language="en", limit="15")
    ids = [hit["id"] for hit in hits.get("search") or [] if hit.get("id")]
    if not ids:
        return []
    props = "claims|labels|aliases|sitelinks"
    answer = _wikidata(action="wbgetentities", ids="|".join(ids), props=props, languages="en")
    entities = answer.get("entities") or {}
    found = []
    for item in entities.values():
        label = ((item.get("labels") or {}).get("en") or {}).get("value")
        names = [label, *(a["value"] for a in (item.get("aliases") or {}).get("en") or [])]
        if not any(same_name(n, name) for n in names):
            continue
        claims = item.get("claims") or {}
        for key in ("P10311", "P856"):  # official jobs address, official website
            values = [
                c["mainsnak"]["datavalue"]["value"]
                for c in claims.get(key) or []
                if c.get("rank") != "deprecated"
                and "datavalue" in c.get("mainsnak", {})
                and "P582" not in (c.get("qualifiers") or {})  # has ended
            ]
            company = any(k in claims for k in _COMPANY)
            if values:
                known = len(item.get("sitelinks") or {})
                found.append((company, known, str(values[0]).replace("http://", "https://", 1)))
                break
    return [url for company, _, url in sorted(found, reverse=True) if company][:3]


# What only organisations have: industry, employees, legal form, founder, chief executive, seat.
_COMPANY = ("P452", "P1128", "P1454", "P112", "P169", "P159")


def by_website(name: str, known: set[tuple[str, str]]) -> list[Found]:
    """Look for the company's own website, and for jobs there."""
    try:
        sites = _websites(name)
    except FetchError:
        sites = []
    if not sites and (words := name_tokens(name)):
        sites = [f"https://{words[-1].replace('-', '')}.com/"]
    found = []
    for url in sites:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        try:
            ats, token = _KNOWN.get(host) or from_url(url)
            if (ats, token) in known:
                continue
            board = CONNECTORS[ats].fetch(token, _Everything())
        except (FetchError, ValueError):
            continue
        known.add((ats, token))
        if board.jobs or board.unchanged:
            found.append(Found(ats, token, board))
    return found


class _Everything:
    """Claims every description is stored, so looking up a name stays one request per board."""

    def __contains__(self, item: object) -> bool:
        return True

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0
