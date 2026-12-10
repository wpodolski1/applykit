import json
import threading
from contextlib import contextmanager
from functools import partial
from http.server import (
    BaseHTTPRequestHandler,
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path
from shutil import which

import pytest
from playwright.sync_api import sync_playwright

from job.browser import open_application
from job.config import Settings, load_profile


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@contextmanager
def serve(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="session")
def fixture_url():
    handler = partial(QuietHandler, directory=Path(__file__).parent / "fixtures")
    with serve(handler) as base_url:
        yield f"{base_url}/application.html"


@pytest.fixture
def approved_profile(tmp_path):
    raw = Path("examples/profile.example.yaml").read_text(encoding="utf-8")
    profile = tmp_path / "profile.yaml"
    profile.write_text(
        raw.replace("approved: false", "approved: true"), encoding="utf-8"
    )
    (tmp_path / "cv.pdf").write_bytes(b"%PDF-1.4\nfictional test CV\n")
    return load_profile(profile)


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


@pytest.fixture
def fake_ollama():
    received = []

    class OllamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            if self.path == "/api/show":
                body = b'{"model_info":{"general.architecture":"fixture"}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path != "/api/chat":
                self.send_error(404)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            payload = json.loads(request["messages"][-1]["content"])
            received.append(payload)
            mappings = [
                {
                    "field_id": field["id"],
                    "profile_key": "city",
                    "review_required": False,
                }
                for field in payload["fields"]
                if field["label"] == "W jakim mieście mieszkasz?"
            ]
            body = (
                json.dumps(
                    {
                        "model": request["model"],
                        "created_at": "2026-01-01T00:00:00Z",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"mappings": mappings}),
                        },
                        "done": True,
                        "done_reason": "stop",
                    }
                ).encode()
                + b"\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with serve(OllamaHandler) as url:
        yield url, received
