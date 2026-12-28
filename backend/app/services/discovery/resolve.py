"""Find the job board of a company, from an address or from its name."""

import html
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from app.connectors import CONNECTORS, UNSUPPORTED
from app.connectors.base import TOKEN, Board
from app.connectors.http import FetchError, get_page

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


class Unsupported(Exception):
    """The careers page runs on a platform without a connector."""


def _platform_of(url: str) -> tuple[str, str] | None:
    for connector in CONNECTORS.values():
        if token := connector.token_from_url(url):
            return connector.id, token
    return None


def _unsupported_of(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for name, domains in UNSUPPORTED.items():
        if any(host == d or host.endswith(f".{d}") for d in domains):
            return name
    return None


def _scan(page: str, base: str) -> tuple[str, str] | str | None:
    """Look for a board in a page's links, scripts and embeds."""
    text = html.unescape(page).replace("\\/", "/").replace("\\u002F", "/")
    addresses = [urljoin(base, u) for u in _URL.findall(text)]
    unsupported = None
    for address in addresses:
        try:
            if hit := _platform_of(address):
                return hit
            unsupported = unsupported or _unsupported_of(address)
        except ValueError:
            continue
    return unsupported


def _career_links(page: str, base: str) -> list[str]:
    soup = BeautifulSoup(page, "html.parser")
    site = (urlsplit(base).hostname or "").removeprefix("www.")
    found = []
    for link in soup.find_all("a", href=True):
        try:
            url = urljoin(base, str(link["href"])).split("#")[0]
            host = urlsplit(url).hostname or ""
        except ValueError:
            continue
        same_site = host.removeprefix("www.") == site or host.endswith(f".{site}")
        if same_site and _CAREER_LINK.search(f"{link.get_text(' ')} {url}") and url != base:
            found.append(url)
    return list(dict.fromkeys(found))[:3]


def from_url(url: str) -> tuple[str, str]:
    """Platform and board identifier for a careers page or company website."""
    if hit := _platform_of(url):
        return hit
    if name := _unsupported_of(url):
        raise Unsupported(name)
    final, page = get_page(url)
    if hit := _platform_of(final):
        return hit
    unsupported = _unsupported_of(final)
    result = _scan(page, final)
    if isinstance(result, tuple):
        return result
    unsupported = unsupported or result
    if not unsupported:
        for link in _career_links(page, final):
            try:
                next_final, next_page = get_page(link)
            except FetchError:
                continue
            result = _platform_of(next_final) or _scan(next_page, next_final)
            if isinstance(result, tuple):
                return result
            unsupported = unsupported or _unsupported_of(next_final) or result
    if unsupported:
        raise Unsupported(unsupported)
    raise FetchError("No supported job board was found on this page.")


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
    for connector in CONNECTORS.values():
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


class _Everything:
    """Claims every description is stored, so looking up a name stays one request per board."""

    def __contains__(self, item: object) -> bool:
        return True

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0
