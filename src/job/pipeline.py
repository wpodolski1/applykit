import re
from collections import Counter

from playwright.sync_api import Page

from .extractor import extract
from .mapper import deterministic
from .schemas import Candidate, FieldMetadata, FieldResult, Kind, Status, resolve_value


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


def dry_run(page: Page, candidate: Candidate) -> list[FieldResult]:
    snapshot = extract(page)
    results = []
    for field in snapshot.fields:
        meta = field.metadata
        proposal = deterministic(meta, candidate)
        status = Status.UNRESOLVED
        reason = "No deterministic match"
        if meta.kind in {Kind.UNSUPPORTED, Kind.COMBOBOX}:
            status, reason = Status.UNSUPPORTED, "Control is not supported by this pass"
        elif field.descriptor["disabled"]:
            status, reason = Status.REVIEW, "Control is disabled or read-only"
        elif proposal and resolve_value(candidate, proposal.profile_key) is None:
            status, reason = Status.UNRESOLVED, "Profile value unavailable"
        elif proposal:
            status, reason = Status.PROPOSED, ""
        results.append(
            FieldResult(
                field_id=meta.id,
                label=display_label(meta, candidate),
                status=status,
                profile_key=proposal.profile_key if proposal else None,
                reason=reason,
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
