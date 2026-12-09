import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import which

import pytest
from playwright.sync_api import sync_playwright

from job.browser import open_application
from job.config import Settings


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="session")
def fixture_url():
    handler = partial(QuietHandler, directory=Path(__file__).parent / "fixtures")
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/application.html"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="session")
def browser_settings():
    configured = Settings.from_env().browser_executable
    with sync_playwright() as playwright:
        bundled = Path(playwright.chromium.executable_path)
        executable = configured or (
            str(bundled) if bundled.is_file() else which("chromium")
        )
    if not executable:
        pytest.fail("Install Playwright Chromium or set JOB_AGENT_BROWSER_EXECUTABLE.")
    return Settings(browser_executable=executable)


@pytest.fixture(scope="module")
def browser_session(fixture_url, browser_settings):
    with open_application(fixture_url, browser_settings) as page:
        yield page


@pytest.fixture
def page(browser_session, fixture_url):
    browser_session.goto(fixture_url, wait_until="domcontentloaded")
    return browser_session
