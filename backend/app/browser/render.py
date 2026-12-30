"""Read pages that show their content only in a browser."""

from contextlib import AbstractContextManager
from dataclasses import dataclass

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Request

from app.browser.page import BrowserError, open_page, visit


@dataclass
class Rendered:
    url: str
    html: str
    requested: list[str]  # addresses the page loaded data from


class Renderer:
    """One browser for several pages, started only when it is needed."""

    def __enter__(self) -> "Renderer":
        self._open: AbstractContextManager[Page] | None = None
        self._page: Page | None = None
        return self

    def __exit__(self, *problem: object) -> None:
        if self._open:
            self._open.__exit__(None, None, None)

    def render(self, url: str) -> Rendered:
        if self._page is None:
            self._open = open_page()
            self._page = self._open.__enter__()
        page = self._page
        requested: list[str] = []

        def note(request: Request) -> None:
            if request.resource_type in ("xhr", "fetch", "document", "script"):
                requested.append(request.url)

        page.on("request", note)
        try:
            visit(page, url)
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(800)
            frames = [f.content() for f in page.frames[:10]]
        except PlaywrightError as exc:
            raise BrowserError("The page could not be read.") from exc
        finally:
            page.remove_listener("request", note)
        return Rendered(page.url, "\n".join(frames), requested[:2000])


def render(url: str) -> Rendered:
    with Renderer() as renderer:
        return renderer.render(url)
