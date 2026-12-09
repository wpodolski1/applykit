import argparse
import sys
from pathlib import Path

from .config import ConfigError, Settings, http_origin, load_profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="job-agent", description="Review recruitment form filling locally."
    )
    parser.add_argument("url", metavar="URL", help="application URL")
    parser.add_argument("--profile", type=Path, default=Path("private/profile.yaml"))
    parser.add_argument(
        "--dry-run", action="store_true", help="inspect without filling or uploading"
    )
    args = parser.parse_args(argv)
    try:
        http_origin(args.url)
        Settings.from_env()
        load_profile(args.profile)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    print(
        "Profile validated. Browser inspection and filling are not available in this milestone.",
        file=sys.stderr,
    )
    return 1
