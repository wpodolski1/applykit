import argparse
import sys
from functools import partial
from pathlib import Path

from playwright.sync_api import Error

from .browser import ApplicationBrowserError, keep_open_for_review, open_application
from .config import ConfigError, Settings, http_origin, load_profile
from .ollama_mapping import reason, suggest
from .pipeline import print_report, run_form


def approve_origin(origin: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return (
            input(f"Allow {origin} to receive candidate data before submission? [y/N] ")
            .strip()
            .lower()
            == "y"
        )
    except EOFError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="job-agent", description="Review recruitment form filling locally."
    )
    parser.add_argument("url", metavar="URL", help="application URL")
    parser.add_argument("--profile", type=Path, default=Path("private/profile.yaml"))
    parser.add_argument(
        "--dry-run", action="store_true", help="inspect without filling or uploading"
    )
    parser.add_argument(
        "--reasoning",
        action="store_true",
        help="use grounded contextual reasoning instead of semantic key mapping",
    )
    parser.add_argument(
        "--show-drafts",
        action="store_true",
        help="print private review-only draft text locally (requires --reasoning)",
    )
    args = parser.parse_args(argv)
    if args.show_drafts and not args.reasoning:
        parser.error("--show-drafts requires --reasoning")
    try:
        initial_origin = http_origin(args.url)
        settings = Settings.from_env()
        profile = load_profile(args.profile)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    if not args.dry_run:
        print(
            f"Filling authorizes {initial_origin} to receive candidate data before submission.",
            flush=True,
        )
    try:
        with open_application(args.url, settings) as page:
            print_report(
                run_form(
                    page,
                    profile,
                    initial_origin,
                    dry=args.dry_run,
                    approve=approve_origin,
                    semantic=None if args.reasoning else partial(suggest, settings),
                    reasoning=partial(reason, settings) if args.reasoning else None,
                ),
                show_drafts=args.show_drafts,
            )
            if not args.dry_run:
                print(
                    "Review in Chromium and submit manually. Close the application tab to end the session.",
                    flush=True,
                )
                keep_open_for_review(page)
    except KeyboardInterrupt:
        return 130
    except ApplicationBrowserError as error:
        print(error, file=sys.stderr)
        return 1
    except Error:
        print("Browser page operation failed.", file=sys.stderr)
        return 1
    return 0
