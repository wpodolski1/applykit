import argparse
import sys
from pathlib import Path

from playwright.sync_api import Error

from .browser import open_application
from .config import ConfigError, Settings, http_origin, load_profile
from .pipeline import dry_run, print_report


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
        settings = Settings.from_env()
        profile = load_profile(args.profile)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    if not args.dry_run:
        print(
            "Filling is not available yet. Use --dry-run to inspect the form.",
            file=sys.stderr,
        )
        return 1
    try:
        with open_application(args.url, settings) as page:
            print_report(dry_run(page, profile.candidate))
    except Error:
        print(
            "Browser unavailable or navigation failed. Check the URL and Chromium setup.",
            file=sys.stderr,
        )
        return 1
    return 0
