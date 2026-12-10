import os
import re
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import ValidationError

from .schemas import Candidate


class ConfigError(ValueError):
    """Safe to display: messages must not include input data."""


def http_origin(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ConfigError(
            "Expected an HTTP(S) URL with a valid host and port."
        ) from None
    if (
        parts.scheme not in {"http", "https"}
        or not host
        or not host.isascii()
        or parts.username is not None
        or parts.password is not None
        or any(ord(char) <= 32 or ord(char) == 127 or char == "\\" for char in url)
    ):
        raise ConfigError("Expected an HTTP(S) URL without credentials or whitespace.")
    authority = f"[{host}]" if ":" in host else host
    default_port = 443 if parts.scheme == "https" else 80
    suffix = f":{port}" if port is not None and port != default_port else ""
    return f"{parts.scheme}://{authority}{suffix}"


def _local_endpoint(url: str) -> str:
    origin = http_origin(url)
    parts = urlsplit(url)
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ConfigError(
            "Expected an Ollama origin without a path, query or fragment."
        )
    host = urlsplit(origin).hostname
    if host == "localhost":
        # Pin the address: never depend on name resolution for locality.
        return origin.replace("://localhost", "://127.0.0.1")
    try:
        if host and "%" not in host and ip_address(host).is_loopback:
            return origin
    except ValueError:
        pass
    raise ConfigError("Remote Ollama is not supported. Use a loopback endpoint.")


def _check_model(model: str) -> None:
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}", model)
        or "://" in model
        or model.casefold().endswith((":cloud", "-cloud"))
    ):
        raise ConfigError(
            "Expected a local Ollama model name, not a cloud model or URL."
        )


@dataclass(frozen=True)
class Settings:
    browser_executable: str | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    reasoning_model_override: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ollama_url", _local_endpoint(self.ollama_url))
        _check_model(self.ollama_model)
        if self.reasoning_model_override is not None:
            _check_model(self.reasoning_model_override)

    @property
    def reasoning_model(self) -> str:
        return self.reasoning_model_override or self.ollama_model

    @classmethod
    def from_env(cls) -> "Settings":
        defaults = cls()
        endpoint = os.getenv("JOB_AGENT_OLLAMA_URL", defaults.ollama_url)
        model = os.getenv("JOB_AGENT_OLLAMA_MODEL", defaults.ollama_model).strip()
        override = os.getenv("JOB_AGENT_REASONING_MODEL")
        return cls(
            os.getenv("JOB_AGENT_BROWSER_EXECUTABLE") or None,
            endpoint,
            model,
            override.strip() if override is not None else None,
        )


@dataclass(frozen=True)
class LoadedProfile:
    candidate: Candidate
    directory: Path
    approved_file: Path | None

    def cv_for_upload(self) -> Path | None:
        path = _cv_path(self.candidate, self.directory)
        if path != self.approved_file:
            raise ConfigError("The approved CV target changed after profile loading.")
        return path


def _cv_path(candidate: Candidate, directory: Path) -> Path | None:
    if candidate.cv is None:
        return None
    raw = candidate.cv.path
    path = Path(raw)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in raw
        or ":" in raw
        or "\0" in raw
    ):
        raise ConfigError(
            "CV must be a relative file path within the profile directory."
        )
    try:
        resolved = (directory / path).resolve(strict=candidate.cv.approved)
        if not resolved.is_relative_to(directory):
            raise ConfigError("CV must resolve within the profile directory.")
        if candidate.cv.approved and not resolved.is_file():
            raise ConfigError("The approved CV must be an existing regular file.")
    except (OSError, RuntimeError):
        raise ConfigError("The CV path could not be resolved.") from None
    return resolved if candidate.cv.approved else None


def load_profile(path: Path) -> LoadedProfile:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        directory = path.resolve(strict=True).parent
    except (OSError, RuntimeError, UnicodeError, yaml.YAMLError):
        raise ConfigError("Cannot read profile as safe UTF-8 YAML.") from None
    try:
        candidate = Candidate.model_validate(data)
    except ValidationError as error:
        fields = Candidate.model_fields
        locations = sorted(
            {
                item["loc"][0]
                for item in error.errors()
                if item["loc"] and item["loc"][0] in fields
            }
        )
        hint = (
            f" Check: {', '.join(locations)}."
            if locations
            else " Use the example profile schema."
        )
        raise ConfigError(f"Invalid candidate profile.{hint}") from None
    return LoadedProfile(candidate, directory, _cv_path(candidate, directory))
