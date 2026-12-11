import json
import os
import selectors
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import Error
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from job import browser, cli


def _read_until(process: subprocess.Popen[bytes], marker: bytes) -> str:
    assert process.stdout is not None
    stream = process.stdout.fileno()
    deadline = monotonic() + 10
    output = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stream, selectors.EVENT_READ)
        while marker not in output and selector.select(max(0, deadline - monotonic())):
            chunk = os.read(stream, 8192)
            if not chunk:
                break
            output.extend(chunk)
    text = output.decode("utf-8", errors="replace")
    assert marker in output, text
    return text


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry-run", "fill-and-review"])
def test_cli_against_local_fixture(
    dry_run, fixture_url, browser_settings, approved_profile, fake_ollama
):
    endpoint, model_requests = fake_ollama
    env = os.environ.copy()
    env.pop("OLLAMA_API_KEY", None)
    env.update(
        JOB_AGENT_BROWSER_EXECUTABLE=browser_settings.browser_executable,
        JOB_AGENT_OLLAMA_URL=endpoint,
        JOB_AGENT_OLLAMA_MODEL="fixture-only",
    )
    args = [
        str(Path(sys.executable).with_name("job-agent")),
        fixture_url,
        "--profile",
        str(approved_profile.directory / "profile.yaml"),
    ]
    if dry_run:
        completed = subprocess.run(
            [*args, "--dry-run"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        out = completed.stdout
        assert "→ city: proposed" in out
        assert "CV: proposed" in out
        assert "verified" not in out
    else:
        with subprocess.Popen(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            try:
                out = _read_until(
                    process, b"Close the application tab to end the session."
                )
                assert process.poll() is None
                assert "First name → first_name: verified" in out
                assert "→ city: verified" in out
                assert "CV: verified" in out
                assert "Rodzaj umowy → contract_type: verified" in out
                assert "Consent or declaration: manual review" in out
                process.send_signal(signal.SIGINT)
                process.communicate(timeout=5)
                assert process.returncode == 130
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)
    assert "ada@example.invalid" not in out
    assert "Kraków" not in out
    assert "cv.pdf" not in out
    assert len(model_requests) == 1
    payload = json.dumps(model_requests[0], ensure_ascii=False)
    assert "W jakim mieście mieszkasz?" in payload
    assert "previous@example.invalid" not in payload
    assert "ada@example.invalid" not in payload
    assert "Kraków" not in payload
    assert "cv.pdf" not in payload


@pytest.mark.parametrize(
    ("stage", "exception", "diagnostic"),
    [
        ("launch", PlaywrightTimeoutError, "Browser launch failed"),
        ("goto", PlaywrightTimeoutError, "Navigation timed out"),
        ("goto", Error, "Navigation failed"),
        ("inspect", PlaywrightTimeoutError, "Browser page operation failed"),
    ],
)
def test_cli_sanitizes_browser_errors(
    stage, exception, diagnostic, monkeypatch, capsys
):
    manager = MagicMock()
    monkeypatch.setattr(browser, "sync_playwright", lambda: manager)
    monkeypatch.setattr(cli, "load_profile", lambda path: object())
    launch = manager.__enter__.return_value.chromium.launch
    goto = launch.return_value.new_context.return_value.new_page.return_value.goto
    inspect = MagicMock()
    monkeypatch.setattr(cli, "run_form", inspect)
    operation = {"launch": launch, "goto": goto, "inspect": inspect}[stage]
    operation.side_effect = exception(
        "https://example.invalid/private?token=secret /home/private/cv.pdf "
        "ada@example.invalid"
    )

    assert cli.main(["https://example.invalid/private?token=secret", "--dry-run"]) == 1
    captured = capsys.readouterr()
    assert diagnostic in captured.err
    for private in ("example.invalid", "token=secret", "/home/private", "cv.pdf"):
        assert private not in captured.err + captured.out


@pytest.mark.parametrize(
    ("headless", "expected_no_viewport"),
    [(False, True), (True, False)],
)
def test_open_application_sets_no_viewport_only_when_headed(
    headless, expected_no_viewport, monkeypatch
):
    manager = MagicMock()
    monkeypatch.setattr(browser, "sync_playwright", lambda: manager)
    launch = manager.__enter__.return_value.chromium.launch
    new_context = launch.return_value.new_context

    with browser.open_application(
        "https://example.invalid/apply", browser.Settings(), headless=headless
    ):
        pass

    assert launch.call_args.kwargs["headless"] is headless
    assert new_context.call_args.kwargs["no_viewport"] is expected_no_viewport
