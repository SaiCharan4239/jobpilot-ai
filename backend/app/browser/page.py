"""Open an application page in a browser of its own. Nothing is kept between two applications."""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, sync_playwright

from app.browser.guard import Guard
from app.core.config import get_settings

log = logging.getLogger(__name__)
SIZE = {"width": 1100, "height": 900}
NAVIGATION_MS = 45_000
_at_once = threading.BoundedSemaphore(2)  # each browser takes a few hundred megabytes


class BrowserError(Exception):
    """The message is fit to show to a person."""


def web_address(url: str) -> bool:
    parts = urlsplit(url)
    test = get_settings().environment == "test"
    return bool(parts.hostname) and (parts.scheme == "https" or (test and parts.scheme == "http"))


@contextmanager
def open_page() -> Iterator[Page]:
    s = get_settings()
    with _at_once, Guard() as guard, sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                executable_path=s.browser_path or None,
                chromium_sandbox=s.browser_sandbox,
                proxy={"server": guard.url},
                args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
            )
        except PlaywrightError as exc:
            log.error("The browser did not start: %s", exc)
            raise BrowserError(
                "The browser that reads websites is not installed or could not start."
            ) from exc
        try:
            context = browser.new_context(
                viewport=SIZE, accept_downloads=False, service_workers="block", locale="en-US"
            )
            context.set_default_timeout(8_000)
            page = context.new_page()
            page.on("dialog", lambda dialog: dialog.dismiss())
            yield page
        finally:
            browser.close()


def visit(page: Page, url: str) -> None:
    if not web_address(url):
        raise BrowserError("The address of the application form is not a secure web address.")
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION_MS)
    except PlaywrightError as exc:
        raise BrowserError("The application page could not be opened.") from exc
    settle(page)
    if response and response.status in (401, 403, 429, 503):
        raise BrowserError(
            "This site does not let automated browsers open its form, and JobPilot respects that."
        )
    if response and response.status in (404, 410):
        raise BrowserError("The application page no longer exists. The job may be closed.")
    if response and response.status >= 400:
        raise BrowserError(f"The application page answered with an error ({response.status}).")


def settle(page: Page, most: int = 6_000) -> None:
    """Wait until the page has stopped loading, but not for pages that never do."""
    try:
        page.wait_for_load_state("networkidle", timeout=most)
    except PlaywrightError:
        pass
    page.wait_for_timeout(300)


def follow_link(page: Page, href: str) -> None:
    visit(page, urljoin(page.url, href))


def keep_inside(page: Page) -> None:
    """From here on the page may load only more of itself: scripts, styles and fonts.

    Used to look at the next page of a form before the user approved anything. Whatever could
    carry answers away is refused, and so is leaving the page.
    """

    def decide(route: Route) -> None:
        request = route.request
        if request.method == "GET" and request.resource_type in ("script", "stylesheet", "font"):
            route.continue_()
        else:
            route.abort()

    page.context.route("**/*", decide)
    page.context.route_web_socket("**/*", lambda ws: ws.close())
