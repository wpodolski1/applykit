from collections import Counter
from collections.abc import Callable
from contextlib import nullcontext
from time import monotonic
from typing import TYPE_CHECKING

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
from .mapper import ALIASES, deterministic, normalized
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
    CONSENT,
    CV_LABELS,
    Operation,
    Rejected,
    collect_proposals,
    eligibility,
    required_origins,
    validate,
)

if TYPE_CHECKING:
    from .reasoning_graph import Reasoner

# Only local vocabulary is printable. A page label can contain a signed URL,
# a previous answer or arbitrary instructions even when it looks like a name.
_REPORT_LABELS = {
    normalized(alias): alias.capitalize()
    for aliases in ALIASES.values()
    for alias in aliases
}


def display_label(field: FieldMetadata) -> str:
    label = normalized(field.label)
    if CONSENT.search(label):
        return "Consent or declaration"
    if field.kind == Kind.FILE and label in CV_LABELS:
        return "CV"
    kind = field.kind.value if label else f"unlabelled {field.kind.value}"
    return _REPORT_LABELS.get(
        label, f"{kind.capitalize()} field {field.id.rsplit(':', 1)[-1]}"
    )


def _proposals(
    fields: tuple[Field, ...],
    candidate: Candidate,
    semantic: SemanticMapper | None,
    results: list[FieldResult],
) -> tuple[dict[str, MappingProposal], set[str], set[str]]:
    proposals = {
        field.metadata.id: proposal
        for field in fields
        if (proposal := deterministic(field.metadata, candidate)) is not None
    }
    if semantic is None:
        return proposals, set(), set()
    candidates: list[FieldMetadata] = []
    for field in fields:
        meta = field.metadata
        if field.descriptor["labelSource"] != "semantic":
            continue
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
        return proposals, set(), set()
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
        return proposals, set(), set()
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
    return proposals, duplicates, set(mapped)


def run_form(
    page: Page,
    profile: LoadedProfile,
    initial_origin: str,
    *,
    dry: bool,
    approve: Callable[[str], bool] | None = None,
    semantic: SemanticMapper | None = None,
    reasoning: "Reasoner | None" = None,
    on_field_result: Callable[[str, str, FieldResult], None] | None = None,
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

    # DOMContentLoaded may precede the application widget, even if a search
    # or newsletter form is already visible. Never interact to reveal a form.
    deadline = monotonic() + 2
    snapshot = extract(page)
    while (
        not any(field.descriptor["inScope"] for field in snapshot.fields)
        and monotonic() < deadline
        and not has_application_barrier(page)
    ):
        for field in snapshot.fields:
            field.control.dispose()
        page.wait_for_timeout(200)
        snapshot = extract(page)

    if has_application_barrier(page):
        notice(
            "barrier",
            "Application",
            "Authentication or a browser challenge requires manual handling",
        )
        return results

    def run_pass(fields: tuple[Field, ...], navigation: NavigationGuard) -> None:
        nonlocal upload_attempted
        decisions = {}
        direct = {}
        semantic_ids: set[str] = set()
        proposals, duplicates = {}, set()
        if reasoning is not None:
            from .reasoning_graph import Draft, plan_pass

            plan = plan_pass(
                tuple(f for f in fields if f.identity not in ambiguous),
                profile,
                reasoning,
            )
            decisions, direct = plan["decisions"], plan["direct"]
        else:
            proposals, duplicates, semantic_ids = _proposals(
                fields, profile.candidate, semantic, results
            )
        for field in fields:
            meta = field.metadata
            proposal = proposals.get(meta.id)
            safe_key = None
            source = None
            draft = None
            try:
                if navigation.blocked:
                    raise Rejected(
                        "Stopped after a blocked navigation attempt", Status.REVIEW
                    )
                if field.identity in ambiguous:
                    raise Rejected(
                        "Duplicate field identity in the application", Status.REVIEW
                    )
                if meta.id in duplicates:
                    raise Rejected("Model returned conflicting mappings for the field")
                if reasoning is not None:
                    decision = decisions[meta.id]
                    if meta.id in direct:
                        source = "deterministic"
                    elif meta.id in plan["pending"]:
                        source = "contextual"
                    if isinstance(decision, Rejected):
                        raise decision
                    if isinstance(decision, Draft):
                        if not required_origins(field) <= approved:
                            raise Rejected("An origin is not authorized", Status.REVIEW)
                        source, draft = "draft", decision.text
                        raise Rejected(
                            "Generated draft; review before manual insertion",
                            Status.REVIEW,
                        )
                    action = decision
                else:
                    if meta.id in semantic_ids:
                        source = "semantic"
                    elif proposal or meta.kind == Kind.FILE:
                        source = "deterministic"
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
                    status = Status.PROPOSED
                    evidence = field.descriptor["labelSource"]
                    reason = (
                        ""
                        if evidence == "semantic"
                        else (
                            f"Contextual match from corroborated {evidence}"
                            if source == "contextual"
                            else f"Exact match from {evidence}"
                        )
                    )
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
                label=display_label(meta),
                status=status,
                profile_key=safe_key,
                reason=reason,
                source=source,
                draft=draft,
            )
            if on_field_result is not None:
                on_field_result(field.descriptor["elementId"], meta.label, result)
            previous = reported.get(field.identity)
            if previous is not None and field.identity not in initial_duplicates:
                results[previous] = result
            else:
                reported[field.identity] = len(results)
                results.append(result)

    def duplicates(fields: tuple[Field, ...]) -> set[tuple[Frame, str, Kind]]:
        counts = Counter(
            field.identity for field in fields if field.descriptor["inScope"]
        )
        return {key for key, count in counts.items() if count > 1}

    ambiguous = duplicates(snapshot.fields)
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
                ambiguous = duplicates(refreshed.fields)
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
                                    display_label(field.metadata),
                                    "The control changed after the refresh limit",
                                )
    if navigation.blocked:
        notice(
            "navigation", "Browser navigation", "Navigation blocked during automation"
        )
    if limited:
        notice("scan", "Page scan", "Scan limits reached or a frame changed")
    return results


def print_report(results: list[FieldResult], *, show_drafts: bool = False) -> None:
    for result in results:
        profile_key = result.profile_key
        if profile_key and profile_key.startswith("faq."):
            profile_key = "approved FAQ"
        key = f" → {profile_key}" if profile_key else ""
        reason = f" ({result.reason})" if result.reason else ""
        source = f" [{result.source}]" if result.source else ""
        print(f"- {result.label}{key}: {result.status.value}{reason}{source}")
        if show_drafts and result.draft:
            print(f"  Draft: {result.draft!a}")
    counts = Counter(result.status.value for result in results)
    detail = ", ".join(f"{name}: {count}" for name, count in sorted(counts.items()))
    print(f"{len(results)} results" + (f" ({detail})" if detail else ""))
