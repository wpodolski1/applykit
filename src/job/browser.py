from collections.abc import Generator
from contextlib import contextmanager

from playwright.sync_api import Page, sync_playwright

from .config import ConfigError, Settings, http_origin

TIMEOUT_MS = 5_000


def origin_or_none(url: str) -> str | None:
    try:
        return http_origin(url)
    except ConfigError:
        return None


@contextmanager
def open_application(url: str, settings: Settings) -> Generator[Page]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=False,
            executable_path=settings.browser_executable,
            timeout=TIMEOUT_MS,
        )
        try:
            context = browser.new_context(
                accept_downloads=False, service_workers="block"
            )
            page = context.new_page()
            page.set_default_timeout(TIMEOUT_MS)
            page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            yield page
        finally:
            browser.close()
