import re
from collections import Counter
from collections.abc import Callable
from contextlib import nullcontext

from playwright.sync_api import Page

from .browser import block_automatic_navigation, has_application_barrier
from .config import LoadedProfile
from .executor import execute
from .extractor import extract
from .mapper import deterministic
from .schemas import Candidate, FieldMetadata, FieldResult, Status
from .validator import Rejected, required_origins, validate


def display_label(field: FieldMetadata, candidate: Candidate) -> str:
    label = field.label
    for value in (
        candidate.first_name,
        candidate.last_name,
        candidate.email,
        candidate.phone,
    ):
        if value:
            label = re.sub(
                rf"(?<!\w){re.escape(value)}(?!\w)",
                "[redacted]",
                label,
                flags=re.IGNORECASE,
            )
    return label or f"Unlabelled {field.kind.value} field"


def run_form(
    page: Page,
    profile: LoadedProfile,
    initial_origin: str,
    *,
    dry: bool,
    approve: Callable[[str], bool] | None = None,
) -> list[FieldResult]:
    if has_application_barrier(page):
        return [
            FieldResult(
                field_id="barrier",
                label="Application",
                status=Status.REVIEW,
                reason="Authentication or a browser challenge requires manual handling",
            )
        ]
    snapshot = extract(page)
    candidate = profile.candidate
    results: list[FieldResult] = []
    approved = {initial_origin}
    denied: set[str] = set()
    guard = nullcontext([]) if dry else block_automatic_navigation(page.context)
    with guard as attempts:
        for field in snapshot.fields:
            meta = field.metadata
            proposal = deterministic(meta, candidate)
            safe_key = proposal.profile_key if proposal else None
            try:
                action = validate(field, proposal, profile)
                needed = required_origins(field)
                if not dry and approve:
                    for origin in sorted(needed - approved - denied):
                        (approved if approve(origin) else denied).add(origin)
                if not needed <= approved:
                    raise Rejected("An origin is not authorized", Status.REVIEW)
                if dry:
                    status, reason = Status.PROPOSED, ""
                elif attempts:
                    raise Rejected(
                        "Stopped after a blocked navigation attempt", Status.REVIEW
                    )
                else:
                    status, reason = execute(page, action, profile, approved)
            except Rejected as error:
                status, reason = error.status, str(error)
            results.append(
                FieldResult(
                    field_id=meta.id,
                    label=display_label(meta, candidate),
                    status=status,
                    profile_key=safe_key,
                    reason=reason,
                )
            )
    if attempts:
        results.append(
            FieldResult(
                field_id="navigation",
                label="Browser navigation",
                status=Status.REVIEW,
                reason="Navigation blocked during automation",
            )
        )
    if snapshot.limited:
        results.append(
            FieldResult(
                field_id="scan",
                label="Page scan",
                status=Status.REVIEW,
                reason="Scan limits reached or a frame changed",
            )
        )
    return results


def print_report(results: list[FieldResult]) -> None:
    for result in results:
        key = f" → {result.profile_key}" if result.profile_key else ""
        reason = f" ({result.reason})" if result.reason else ""
        print(f"- {result.label}{key}: {result.status.value}{reason}")
    counts = Counter(result.status.value for result in results)
    detail = ", ".join(f"{name}: {count}" for name, count in sorted(counts.items()))
    print(f"{len(results)} results" + (f" ({detail})" if detail else ""))
