import json
import os
import selectors
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest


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
        assert "W jakim mieście mieszkasz? → city: proposed" in out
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
                assert "W jakim mieście mieszkasz? → city: verified" in out
                assert "CV: verified" in out
                assert "Rodzaj umowy → contract_type: verified" in out
                assert "Zgoda na przetwarzanie danych osobowych: manual review" in out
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
