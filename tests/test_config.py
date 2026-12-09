from pathlib import Path

import pytest

from job.cli import main
from job.config import ConfigError, Settings, http_origin, load_profile
from job.schemas import Candidate, ProfileKey, resolve_value


def write_profile(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "profile.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_fictional_profile_resolves_all_supported_categories():
    profile = load_profile(Path("examples/profile.example.yaml"))
    for key in ProfileKey:
        assert resolve_value(profile.candidate, key) is not None, key
    assert resolve_value(profile.candidate, "experience") == (
        "Fictional Systems: Software Engineer: Maintained automated test suites.",
    )
    assert resolve_value(profile.candidate, "compensation") == "15000 PLN/month"
    assert resolve_value(profile.candidate, "faq.eligible_to_work") is True
    assert resolve_value(profile.candidate, "cv") is None
    assert profile.cv_for_upload() is None


def test_missing_values_stay_absent(tmp_path):
    candidate = load_profile(write_profile(tmp_path, "{}")).candidate
    assert candidate == Candidate()
    assert resolve_value(candidate, "first_name") is None
    assert resolve_value(candidate, "skills") is None
    assert resolve_value(candidate, "faq.unknown") is None


@pytest.mark.parametrize(
    "text",
    [
        "compensation: {amount: -5, currency: PLN, period: month}",
        "compensation: {amount: 500, currency: pln, period: day}",
        "!!python/object/apply:builtins.print ['raw-secret']",
        "raw-secret: 123",
        "first_name: {raw-secret: 123}",
    ],
)
def test_cli_rejects_bad_profile_without_echoing_input(tmp_path, capsys, text):
    profile = write_profile(tmp_path, text)
    assert main(["https://example.invalid/apply", "--profile", str(profile)]) == 2
    err = capsys.readouterr().err
    assert "Configuration error:" in err
    assert "raw-secret" not in err


@pytest.mark.parametrize(
    "path", ["../cv.pdf", "/tmp/cv.pdf", "missing.pdf", "escape.pdf"]
)
def test_approved_cv_must_stay_inside_profile_directory(tmp_path, path):
    private = tmp_path / "private"
    private.mkdir()
    outside = tmp_path / "other.pdf"
    outside.touch()
    (private / "escape.pdf").symlink_to(outside)
    with pytest.raises(ConfigError, match="CV"):
        load_profile(write_profile(private, f"cv: {{path: {path}, approved: true}}"))


def test_approved_cv_rechecked_before_use(tmp_path):
    cv = tmp_path / "cv.pdf"
    cv.touch()
    profile = load_profile(
        write_profile(tmp_path, "cv: {path: cv.pdf, approved: true}")
    )
    assert profile.cv_for_upload() == cv
    other = tmp_path / "other.pdf"
    other.touch()
    cv.unlink()
    cv.symlink_to(other)
    with pytest.raises(ConfigError, match="target changed"):
        profile.cv_for_upload()


def test_remote_inference_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("JOB_AGENT_OLLAMA_URL", "https://example.invalid")
    monkeypatch.delenv("JOB_AGENT_ALLOW_REMOTE_OLLAMA", raising=False)
    with pytest.raises(ConfigError, match="Remote Ollama"):
        Settings.from_env()
    monkeypatch.setenv("JOB_AGENT_ALLOW_REMOTE_OLLAMA", "1")
    assert Settings.from_env().ollama_url == "https://example.invalid"


def test_origins_preserve_scheme_and_nondefault_port():
    assert http_origin("https://Example.invalid:443/apply") == "https://example.invalid"
    assert http_origin("http://[::1]:8000/apply") == "http://[::1]:8000"
    with pytest.raises(ConfigError, match="credentials"):
        http_origin("https://user:pass@example.invalid/apply")
