import re
from collections import Counter
from collections.abc import Callable
from contextlib import nullcontext

from playwright.sync_api import Frame, Page

from .browser import (
    NavigationGuard,
    block_automatic_navigation,
    has_application_barrier,
    origin_or_none,
)
from .config import LoadedProfile
from .executor import execute
from .extractor import Field, extract
from .mapper import deterministic
from .ollama_mapping import MappingUnavailable, SemanticMapper
from .schemas import (
    MAX_SEMANTIC_FIELDS,
    Candidate,
    FieldMetadata,
    FieldResult,
    Kind,
    MappingProposal,
    Status,
)
from .validator import (
    Operation,
    Rejected,
    collect_proposals,
    eligibility,
    required_origins,
    validate,
)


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


def _proposals(
    fields: tuple[Field, ...],
    candidate: Candidate,
    semantic: SemanticMapper | None,
    results: list[FieldResult],
) -> tuple[dict[str, MappingProposal], set[str]]:
    proposals = {
        field.metadata.id: proposal
        for field in fields
        if (proposal := deterministic(field.metadata, candidate)) is not None
    }
    if semantic is None:
        return proposals, set()
    candidates: list[FieldMetadata] = []
    for field in fields:
        meta = field.metadata
        if meta.id in proposals or meta.kind in {Kind.FILE, Kind.CHECKBOX}:
            continue
        try:
            eligibility(field)
            required_origins(field)
        except Rejected:
            continue
        candidates.append(meta)
        if len(candidates) == MAX_SEMANTIC_FIELDS:
            break
    if not candidates:
        return proposals, set()
    try:
        mapped, duplicates, unknown = collect_proposals(
            semantic(candidates, candidate), {meta.id for meta in candidates}
        )
    except MappingUnavailable as error:
        results.append(
            FieldResult(
                field_id="model",
                label="Semantic mapping",
                status=Status.UNRESOLVED,
                reason=str(error),
            )
        )
        return proposals, set()
    proposals.update(mapped)
    if unknown:
        results.append(
            FieldResult(
                field_id="model-ids",
                label="Semantic mapping",
                status=Status.FAILED,
                reason="Model proposed out-of-scope field IDs",
            )
        )
    return proposals, duplicates


def run_form(
    page: Page,
    profile: LoadedProfile,
    initial_origin: str,
    *,
    dry: bool,
    approve: Callable[[str], bool] | None = None,
    semantic: SemanticMapper | None = None,
) -> list[FieldResult]:
    results: list[FieldResult] = []
    approved = {initial_origin}
    denied: set[str] = set()
    attempted: set[tuple[Frame, str, Kind]] = set()
    reported: dict[tuple[Frame, str, Kind], int] = {}
    upload_attempted = False

    def notice(identity: str, label: str, reason: str) -> None:
        results.append(
            FieldResult(
                field_id=identity, label=label, status=Status.REVIEW, reason=reason
            )
        )

    if has_application_barrier(page):
        notice(
            "barrier",
            "Application",
            "Authentication or a browser challenge requires manual handling",
        )
        return results

    def run_pass(fields: tuple[Field, ...], navigation: NavigationGuard) -> None:
        nonlocal upload_attempted
        candidate = profile.candidate
        proposals, duplicates = _proposals(fields, candidate, semantic, results)
        for field in fields:
            meta = field.metadata
            proposal = proposals.get(meta.id)
            safe_key = None
            try:
                if navigation.blocked:
                    raise Rejected(
                        "Stopped after a blocked navigation attempt", Status.REVIEW
                    )
                if meta.id in duplicates:
                    raise Rejected("Model returned conflicting mappings for the field")
                action = validate(field, proposal, profile)
                safe_key = action.profile_key
                needed = required_origins(field)
                if not dry and approve:
                    for origin in sorted(needed - approved - denied):
                        (approved if approve(origin) else denied).add(origin)
                if not needed <= approved:
                    raise Rejected("An origin is not authorized", Status.REVIEW)
                if dry:
                    if field.descriptor["widget"] and not meta.options:
                        raise Rejected(
                            "Options are only available during interaction",
                            Status.REVIEW,
                        )
                    status, reason = Status.PROPOSED, ""
                else:
                    if field.identity in attempted or (
                        action.operation == Operation.UPLOAD and upload_attempted
                    ):
                        raise Rejected(
                            "Another matching control was already attempted",
                            Status.REVIEW,
                        )
                    attempted.add(field.identity)
                    upload_attempted |= action.operation == Operation.UPLOAD
                    status, reason = execute(
                        page, action, profile, approved, navigation
                    )
            except Rejected as error:
                status, reason = error.status, str(error)
            result = FieldResult(
                field_id=meta.id,
                label=display_label(meta, candidate),
                status=status,
                profile_key=safe_key,
                reason=reason,
            )
            previous = reported.get(field.identity)
            if previous is not None and field.identity not in initial_duplicates:
                results[previous] = result
            else:
                reported[field.identity] = len(results)
                results.append(result)

    snapshot = extract(page)
    counts = Counter(field.identity for field in snapshot.fields)
    initial_duplicates = {identity for identity, count in counts.items() if count > 1}
    limited = snapshot.limited
    guard = (
        nullcontext(NavigationGuard())
        if dry
        else block_automatic_navigation(page.context)
    )
    with guard as navigation:
        run_pass(snapshot.fields, navigation)
        if attempted and not navigation.blocked and not page.is_closed():
            if has_application_barrier(page):
                notice(
                    "barrier",
                    "Application",
                    "Authentication or a browser challenge requires manual handling",
                )
            elif origin_or_none(page.url) in approved:
                refreshed = extract(page)
                limited |= refreshed.limited
                previous = {
                    field.identity: field.descriptor for field in snapshot.fields
                }
                changed = tuple(
                    field
                    for field in refreshed.fields
                    if field.identity not in attempted
                    and previous.get(field.identity) != field.descriptor
                )
                if changed and not navigation.blocked:
                    run_pass(changed, navigation)
                    if (
                        not navigation.blocked
                        and not page.is_closed()
                        and origin_or_none(page.url) in approved
                    ):
                        final = extract(page)
                        limited |= final.limited
                        previous = {
                            field.identity: field.descriptor
                            for field in refreshed.fields
                        }
                        for field in final.fields:
                            if (
                                field.identity not in attempted
                                and previous.get(field.identity) != field.descriptor
                            ):
                                notice(
                                    field.metadata.id,
                                    display_label(field.metadata, profile.candidate),
                                    "The control changed after the refresh limit",
                                )
    if navigation.blocked:
        notice(
            "navigation", "Browser navigation", "Navigation blocked during automation"
        )
    if limited:
        notice("scan", "Page scan", "Scan limits reached or a frame changed")
    return results


def print_report(results: list[FieldResult]) -> None:
    for result in results:
        key = f" → {result.profile_key}" if result.profile_key else ""
        reason = f" ({result.reason})" if result.reason else ""
        print(f"- {result.label}{key}: {result.status.value}{reason}")
    counts = Counter(result.status.value for result in results)
    detail = ", ".join(f"{name}: {count}" for name, count in sorted(counts.items()))
    print(f"{len(results)} results" + (f" ({detail})" if detail else ""))
