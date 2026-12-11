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
    optional_example_keys = {ProfileKey.ADDRESS, ProfileKey.POSTAL_CODE}
    for key in ProfileKey:
        if key in optional_example_keys:
            assert resolve_value(profile.candidate, key) is None, key
        else:
            assert resolve_value(profile.candidate, key) is not None, key
    assert resolve_value(profile.candidate, "experience") == (
        "Fictional Systems: Software Engineer: Maintained automated test suites.",
    )
    assert resolve_value(profile.candidate, "compensation") == "15000 PLN/month"
    assert resolve_value(profile.candidate, "faq.eligible_to_work") is True
    assert resolve_value(profile.candidate, "cv") is None
    assert profile.cv_for_upload() is None


def test_optional_address_and_postal_code_profile_fields(tmp_path):
    omitted = load_profile(write_profile(tmp_path, "first_name: Ada\n")).candidate
    assert omitted.address is None
    assert omitted.postal_code is None
    assert resolve_value(omitted, ProfileKey.ADDRESS) is None
    assert resolve_value(omitted, ProfileKey.POSTAL_CODE) is None

    populated = load_profile(
        write_profile(
            tmp_path,
            'address: "  ul. Przykładowa 10  "\npostal_code: " 30-001 "\n',
        )
    ).candidate
    assert populated.address == "ul. Przykładowa 10"
    assert populated.postal_code == "30-001"
    assert resolve_value(populated, ProfileKey.ADDRESS) == "ul. Przykładowa 10"
    assert resolve_value(populated, ProfileKey.POSTAL_CODE) == "30-001"

    with pytest.raises(ConfigError):
        load_profile(write_profile(tmp_path, 'address: "   "\n'))
    with pytest.raises(ConfigError):
        load_profile(write_profile(tmp_path, "postal_code: 30001\n"))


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


@pytest.mark.parametrize("legacy_override", ["0", "1"])
def test_remote_inference_cannot_be_enabled(monkeypatch, legacy_override):
    monkeypatch.setenv("JOB_AGENT_OLLAMA_URL", "https://example.invalid")
    monkeypatch.setenv("JOB_AGENT_ALLOW_REMOTE_OLLAMA", legacy_override)
    with pytest.raises(ConfigError, match="Remote Ollama"):
        Settings.from_env()


def test_local_models_inherit_or_override_without_changing_mapping(monkeypatch):
    monkeypatch.setenv("JOB_AGENT_OLLAMA_URL", "http://localhost:11434/")
    monkeypatch.setenv("JOB_AGENT_OLLAMA_MODEL", "fictional:4b")
    monkeypatch.delenv("JOB_AGENT_REASONING_MODEL", raising=False)
    settings = Settings.from_env()
    assert settings.ollama_url == "http://127.0.0.1:11434"
    assert settings.reasoning_model == settings.ollama_model == "fictional:4b"
    monkeypatch.setenv("JOB_AGENT_REASONING_MODEL", "custom/other:1b")
    settings = Settings.from_env()
    assert settings.reasoning_model == "custom/other:1b"
    assert settings.ollama_model == "fictional:4b"


@pytest.mark.parametrize("var", ["JOB_AGENT_OLLAMA_MODEL", "JOB_AGENT_REASONING_MODEL"])
@pytest.mark.parametrize("name", [" ", "test:CLOUD", "test:8b-cloud", "https://host"])
def test_invalid_or_cloud_models_are_rejected(monkeypatch, var, name):
    monkeypatch.setenv(var, name)
    with pytest.raises(ConfigError, match="local Ollama model"):
        Settings.from_env()


@pytest.mark.parametrize(
    "endpoint",
    ["http://localhost.invalid", "http://user@localhost", "http://[::1]:11434/?key=x"],
)
def test_direct_settings_construction_cannot_bypass_locality(endpoint):
    with pytest.raises(ConfigError):
        Settings(ollama_url=endpoint)


def test_origins_preserve_scheme_and_nondefault_port():
    assert http_origin("https://Example.invalid:443/apply") == "https://example.invalid"
    assert http_origin("http://[::1]:8000/apply") == "http://[::1]:8000"
    with pytest.raises(ConfigError, match="credentials"):
        http_origin("https://user:pass@example.invalid/apply")
