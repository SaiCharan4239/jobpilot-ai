"""Outbound HTTP for discovery. Addresses can come from users, so they are not trusted."""

import ipaddress
import json
import socket
import threading
import time
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.request import getproxies
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "JobPilotBot/0.2"
MAX_API_BYTES = 80 * 1024 * 1024  # large employers publish well over 10 MB
MAX_PAGE_BYTES = 4 * 1024 * 1024
MIN_DELAY = 0.25  # seconds between requests to one host

_transport: httpx.BaseTransport | None = None  # tests put a stand-in here
_last_request: dict[str, float] = {}
_lock = threading.Lock()


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(transport=_transport, timeout=timeout, follow_redirects=False)


class FetchError(Exception):
    """Message is fit to show to a person."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _wait_turn(host: str) -> None:
    """Space out requests to the same host across threads."""
    with _lock:
        now = time.monotonic()
        start = max(now, _last_request.get(host, 0) + MIN_DELAY)
        _last_request[host] = start
    time.sleep(max(0, start - now))


def _read(response: httpx.Response, limit: int, deadline: float) -> bytes:
    chunks, size = [], 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > limit:
            raise FetchError("The page is too large to read.")
        if time.monotonic() > deadline:
            raise FetchError("The site took too long to answer.")
        chunks.append(chunk)
    return b"".join(chunks)


def get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    """Read a job platform's public API. `url` is built by a connector, never by a user."""
    host = urlsplit(url).netloc
    for attempt in range(3):
        _wait_turn(host)
        try:
            with (
                _client(30) as client,
                client.stream(
                    "GET",
                    url,
                    params=params,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                ) as response,
            ):
                if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                    retry = response.headers.get("retry-after", "")
                    time.sleep(min(int(retry), 30) if retry.isdigit() else 2 * (attempt + 1))
                    continue
                if response.status_code == 404:
                    raise FetchError("This job board does not exist.", 404)
                if response.status_code != 200:
                    raise FetchError(
                        f"The job platform answered with status {response.status_code}.",
                        response.status_code,
                    )
                return json.loads(_read(response, MAX_API_BYTES, time.monotonic() + 120))
        except httpx.HTTPError as exc:
            if attempt == 2:
                raise FetchError("The job platform could not be reached.") from exc
            time.sleep(1 + attempt)
        except ValueError as exc:
            raise FetchError("The job platform sent an unreadable answer.") from exc
    raise FetchError("The job platform could not be reached.")


def _public_address(host: str) -> str:
    """Resolve a host, refusing anything that is not on the public internet."""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise FetchError("The site's address could not be found.") from exc
    if not found or not all(ipaddress.ip_address(str(a).split("%")[0]).is_global for a in found):
        raise FetchError("This address is not a public website.")
    return str(sorted(found, key=lambda a: ":" in str(a))[0])  # IPv4 first


def _get_once(url: str, limit: int, seconds: int = 30) -> tuple[int, str | None, bytes]:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or parts.port not in (None, 443) or parts.username:
        raise FetchError("Only https:// web addresses can be read.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal or "." not in host or host.endswith((".local", ".internal", ".localhost")):
        raise FetchError("This address is not a public website.")

    request_url = httpx.URL(url)
    extensions: dict[str, Any] = {}
    if "https" not in getproxies():
        # Connect to the exact address that was checked, so DNS cannot change in between.
        # Behind an outbound proxy the proxy resolves names and enforces its own policy.
        request_url = request_url.copy_with(host=_public_address(host))
        extensions["sni_hostname"] = host
    _wait_turn(host)
    try:
        with (
            _client(15) as client,
            client.stream(
                "GET",
                request_url,
                headers={"User-Agent": USER_AGENT, "Host": host, "Accept": "text/html,*/*;q=0.5"},
                extensions=extensions,
            ) as response,
        ):
            body = b""
            if not response.is_redirect:
                body = _read(response, limit, time.monotonic() + seconds)
            return response.status_code, response.headers.get("location"), body
    except httpx.HTTPError as exc:
        raise FetchError("The site could not be reached.") from exc


def _follow(url: str, limit: int, seconds: int = 30) -> tuple[int, str, bytes]:
    for _ in range(5):
        status, location, body = _get_once(url, limit, seconds)
        if not location:
            return status, url, body
        url = urljoin(url, location)
    raise FetchError("The site redirects too many times.")


def _allowed_by_robots(url: str) -> bool:
    root = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    try:
        status, _, body = _follow(f"{root}/robots.txt", 512 * 1024)
    except FetchError:
        return True  # the page request itself will report the problem
    if status != 200:
        return True
    rules = RobotFileParser()
    rules.parse(body.decode("utf-8", "replace").splitlines())
    return rules.can_fetch(USER_AGENT, url)


def get_page(url: str) -> tuple[str, str]:
    """Fetch a careers page a user gave us. Returns the final address and the HTML."""
    if not _allowed_by_robots(url):
        raise FetchError("This site asks automated tools not to read the page.")
    status, final, body = _follow(url, MAX_PAGE_BYTES)
    if status != 200:
        raise FetchError(f"The page answered with status {status}.", status)
    return final, body.decode("utf-8", "replace")


def get_file(url: str, limit: int) -> bytes:
    """Download a published file from a fixed official source."""
    status, _, body = _follow(url, limit, seconds=180)
    if status != 200:
        raise FetchError(f"The source answered with status {status}.", status)
    return body
