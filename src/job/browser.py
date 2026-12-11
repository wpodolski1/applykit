import re
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from playwright.sync_api import (
    BrowserContext,
    Error,
    Frame,
    Page,
    Route,
    sync_playwright,
)
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .config import ConfigError, Settings, http_origin

BROWSER_TIMEOUT_MS = 30_000
NAVIGATION_TIMEOUT_MS = 30_000
ACTION_TIMEOUT_MS = 5_000


class ApplicationBrowserError(RuntimeError):
    """Browser diagnostic safe to display without exposing Playwright call logs."""


def origin_or_none(url: str) -> str | None:
    try:
        return http_origin(url)
    except ConfigError:
        return None


@contextmanager
def open_application(
    url: str, settings: Settings, *, headless: bool = False
) -> Generator[Page]:
    with ExitStack() as stack:
        try:
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(
                headless=headless,
                executable_path=settings.browser_executable,
                timeout=BROWSER_TIMEOUT_MS,
            )
        except Error:
            raise ApplicationBrowserError(
                "Browser launch failed. Check the Chromium installation and display."
            ) from None
        stack.callback(browser.close)
        context = browser.new_context(
            accept_downloads=False,
            service_workers="block",
            no_viewport=not headless,
        )
        page = context.new_page()
        page.set_default_timeout(ACTION_TIMEOUT_MS)
        try:
            page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=NAVIGATION_TIMEOUT_MS,
            )
        except PlaywrightTimeoutError:
            raise ApplicationBrowserError(
                "Navigation timed out. Check the connection and try again."
            ) from None
        except Error:
            raise ApplicationBrowserError(
                "Navigation failed. Check the application URL and connection."
            ) from None
        yield page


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


_CHALLENGE_FRAME_URL = re.compile(
    r"(?:hcaptcha(?:-enclave\.html)?|recaptcha|challenges\.cloudflare\.com|turnstile|arkoselabs|funcaptcha)",
    re.IGNORECASE,
)
_NODE_VISIBLE = """el => el.checkVisibility({
    visibilityProperty: true, opacityProperty: true
}) && Array.from(el.getClientRects()).some(r => r.width > 0 && r.height > 0)
   && !el.closest('[hidden],[inert],[aria-hidden=true i]')"""
_ANY_VISIBLE = """els => els.some(el =>
    el.checkVisibility({visibilityProperty: true, opacityProperty: true}) &&
    Array.from(el.getClientRects()).some(r => r.width > 0 && r.height > 0) &&
    !el.closest('[hidden],[inert],[aria-hidden=true i]')
)"""


def frame_visible(frame: Frame) -> bool:
    while (parent := frame.parent_frame) is not None:
        owner = frame.frame_element()
        try:
            if not owner.evaluate(_NODE_VISIBLE):
                return False
        finally:
            owner.dispose()
        frame = parent
    return True


def has_application_barrier(page: Page) -> bool:
    challenge = (
        "input[type=password i], "
        "iframe[title*=captcha i], "
        'iframe[src*="recaptcha" i], '
        'iframe[src*="hcaptcha" i], '
        'iframe[name*="hcaptcha" i], '
        'iframe[id*="hcaptcha" i], '
        "iframe[data-hcaptcha-widget-id], "
        'iframe[src*="challenges.cloudflare.com" i], '
        ".cf-turnstile, #challenge-form"
    )
    for frame in page.frames:
        if frame.is_detached():
            continue
        try:
            if not frame_visible(frame):
                continue
            if frame.parent_frame is not None and _CHALLENGE_FRAME_URL.search(
                frame.url
            ):
                return True
            if frame.locator(challenge).evaluate_all(_ANY_VISIBLE):
                return True
        except Error:
            if frame.is_detached():
                continue
            if frame.parent_frame is not None and _CHALLENGE_FRAME_URL.search(
                frame.url
            ):
                return True
    return False
