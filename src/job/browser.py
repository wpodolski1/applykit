from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from playwright.sync_api import BrowserContext, Page, Route, sync_playwright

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


@dataclass
class NavigationGuard:
    blocked: bool = False


@contextmanager
def block_automatic_navigation(context: BrowserContext) -> Generator[NavigationGuard]:
    state = NavigationGuard()

    def guard(route: Route) -> None:
        if route.request.is_navigation_request():
            state.blocked = True
            route.abort("blockedbyclient")
        else:
            route.fallback()

    context.route("**/*", guard)
    try:
        yield state
    finally:
        context.unroute("**/*", guard)


def keep_open_for_review(page: Page) -> None:
    if not page.is_closed():
        page.wait_for_event("close", timeout=0)


def has_application_barrier(page: Page) -> bool:
    challenge = (
        "input[type=password]:visible, iframe[title*=CAPTCHA i]:visible, "
        'iframe[src*="recaptcha"]:visible, iframe[src*="hcaptcha"]:visible, '
        ".cf-turnstile:visible, #challenge-form:visible"
    )
    return bool(page.locator(challenge).count())
