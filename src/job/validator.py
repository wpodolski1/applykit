import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .browser import origin_or_none
from .config import ConfigError, LoadedProfile
from .extractor import Field
from .mapper import deterministic, normalized
from .schemas import (
    Candidate,
    Kind,
    MappingProposal,
    ProfileKey,
    ProfileValue,
    Status,
    resolve_value,
)


class Operation(StrEnum):
    FILL = "fill"
    SELECT = "select"
    CHECK = "check"
    UPLOAD = "upload"
    COMBOBOX = "combobox"


@dataclass(frozen=True)
class WidgetSelection:
    value: str | tuple[str, ...]
    indices: tuple[int, ...] | None


@dataclass(frozen=True)
class Action:
    field: Field
    operation: Operation
    value: str | tuple[int, ...] | bool | Path | WidgetSelection
    profile_key: str | None = None


class Rejected(ValueError):
    def __init__(self, reason: str, status: Status = Status.FAILED):
        super().__init__(reason)
        self.status = status


CONSENT = re.compile(
    r"\b(?:consent|privacy|gdpr|marketing|newsletter|declaration|declare|acknowledge|"
    r"terms|policy|agreement|agree|accept|waiver|certify|attest|swear|authorize|rodo|zgod\w*|oświadcz\w*|"
    r"akcept\w*|regulamin\w*|prywatno\w*|przetwarzan\w*|potwierdz\w*)\b"
)
CV_LABELS = {
    "cv",
    "resume",
    "résumé",
    "curriculum vitae",
    "upload cv",
    "attach cv",
    "załącz cv",
    "życiorys",
}
CHOICE_ALIASES = {
    "yes": {"tak"},
    "no": {"nie"},
    "remote": {"zdalna", "zdalnie", "praca zdalna"},
    "hybrid": {"hybrydowa", "hybrydowo", "praca hybrydowa"},
    "onsite": {"on site", "stacjonarna", "stacjonarnie", "praca stacjonarna"},
    "full time": {"pełny etat", "pełen etat"},
    "part time": {"niepełny etat", "część etatu"},
    "employment contract": {"umowa o pracę"},
    "poland": {"polska"},
}
NUMBER = re.compile(r"-?\d+(?:\.\d+)?", re.ASCII)
DIRECT_CONTACT = frozenset(
    {
        ProfileKey.FIRST_NAME,
        ProfileKey.LAST_NAME,
        ProfileKey.EMAIL,
        ProfileKey.PHONE,
    }
)


def collect_proposals(
    proposals: list[MappingProposal], known: set[str]
) -> tuple[dict[str, MappingProposal], set[str], bool]:
    counts = Counter(item.field_id for item in proposals)
    duplicates = {
        identity
        for identity, count in counts.items()
        if count > 1 and identity in known
    }
    accepted = {
        item.field_id: item
        for item in proposals
        if item.field_id in known and counts[item.field_id] == 1
    }
    return accepted, duplicates, not counts.keys() <= known


def reliable_label(field: Field) -> bool:
    """True for native/ARIA names or strictly corroborated structural rows."""
    data = field.descriptor
    return data["labelSource"] == "semantic" or (
        data["labelSource"] == "structural" and data["corroborated"]
    )


def eligibility(field: Field) -> None:
    meta, data = field.metadata, field.descriptor
    if meta.kind == Kind.UNSUPPORTED or (
        meta.kind == Kind.COMBOBOX and not data["widget"]
    ):
        raise Rejected(
            "Control is outside the supported widget subset", Status.UNSUPPORTED
        )
    if not data["inScope"]:
        raise Rejected("Not in an identifiable application form", Status.REVIEW)
    if data["labelSource"] == "ambiguous":
        raise Rejected("Conflicting or ambiguous field labels", Status.REVIEW)
    if not meta.label or data["disabled"]:
        raise Rejected("Control is unlabelled, disabled or read-only", Status.REVIEW)
    text = " ".join(
        (
            data["label"],
            data["context"],
            data["nativeLabel"],
            re.sub(r"(?<=[a-z])(?=[A-Z])", " ", data["name"] or ""),
            re.sub(r"(?<=[a-z])(?=[A-Z])", " ", data["elementId"]),
            data["title"],
            data["placeholder"],
            *(option["label"] for option in data["options"]),
        )
    )
    if CONSENT.search(normalized(text)):
        raise Rejected("Consent and declarations are always manual", Status.REVIEW)
    if not data["visible"]:
        raise Rejected("Control is not visible for interaction", Status.REVIEW)


def required_origins(field: Field) -> frozenset[str]:
    data = field.descriptor
    destination = data["destination"]
    alternates = data["alternates"]
    if (
        not destination
        or len(alternates) > 40
        or data["effectiveOrigin"] != field.frame_origin
    ):
        raise Rejected("Form destination or frame origin is unknown", Status.REVIEW)
    origins = {
        field.top_origin,
        field.frame_origin,
        origin_or_none(destination),
        *(origin_or_none(url) for url in alternates),
    }
    if None in origins:
        raise Rejected("Form destination or frame origin is unknown", Status.REVIEW)
    return frozenset(origin for origin in origins if origin is not None)


def choice_indices(
    field: Field, value: ProfileValue, option_ids: tuple[str, ...]
) -> tuple[int, ...]:
    values = (value,) if isinstance(value, str) else value
    if not isinstance(values, tuple) or not values:
        raise Rejected("Profile value is incompatible with choice control")
    widget = field.descriptor["widget"]
    multiple = field.metadata.kind == Kind.MULTI_SELECT or (
        widget is not None and widget["multiple"]
    )
    if len(values) != 1 and not multiple:
        raise Rejected("More than one profile choice is available", Status.REVIEW)
    options = field.metadata.options
    indices = []
    for item in values:
        needle = normalized(item)
        aliases = CHOICE_ALIASES.get(needle, set()) | {needle}
        matches = [
            i
            for i, option in enumerate(options)
            if not option.disabled and normalized(option.label) in aliases
        ]
        if len(matches) != 1:
            raise Rejected(
                "No unique option matches the approved profile value", Status.REVIEW
            )
        indices.append(matches[0])
    if len(set(indices)) != len(indices):
        raise Rejected("Conflicting profile choices", Status.REVIEW)
    ids = {options[i].id for i in indices}
    if option_ids and (ids != set(option_ids) or len(option_ids) != len(ids)):
        raise Rejected("Proposed options do not match approved profile values")
    return tuple(sorted(indices))


def _faq_matches(profile: Candidate, field: Field, key: str) -> bool:
    entry = profile.faq.get(key[4:])
    return bool(
        entry
        and entry.approved
        and normalized(entry.question) == normalized(field.metadata.label)
    )


def validate(
    field: Field,
    proposal: MappingProposal | None,
    profile: LoadedProfile,
    *,
    format_faq_boolean: bool = False,
) -> Action:
    eligibility(field)
    kind = field.metadata.kind
    if field.descriptor["labelSource"] != "semantic":
        exact = deterministic(field.metadata, profile.candidate)
        allowed_radio_faq = (
            format_faq_boolean
            and kind == Kind.RADIO
            and reliable_label(field)
            and exact is not None
            and proposal is not None
            and exact.profile_key.startswith("faq.")
            and exact.profile_key == proposal.profile_key
        )
        if not allowed_radio_faq and (
            kind not in {Kind.TEXT, Kind.EMAIL, Kind.TEL, Kind.TEXTAREA}
            or not exact
            or not proposal
            or exact.profile_key not in ProfileKey._value2member_map_
            or exact.profile_key != proposal.profile_key
        ):
            raise Rejected(
                "Indirect label needs an exact text-field match", Status.REVIEW
            )
    if kind == Kind.FILE:
        if proposal or normalized(field.metadata.label) not in CV_LABELS:
            raise Rejected("Only a recognized CV field is eligible", Status.REVIEW)
        try:
            path = profile.cv_for_upload()
        except ConfigError as error:
            raise Rejected(str(error)) from None
        if path is None:
            raise Rejected("No explicitly approved CV", Status.REVIEW)
        return Action(field, Operation.UPLOAD, path)
    if proposal is None:
        raise Rejected("No approved mapping", Status.UNRESOLVED)
    if proposal.field_id != field.metadata.id:
        raise Rejected("Unknown or stale field mapping")
    key = proposal.profile_key
    faq = key.startswith("faq.") and _faq_matches(profile.candidate, field, key)
    if key not in ProfileKey._value2member_map_ and not faq:
        raise Rejected("Profile key is not approved for this field")
    if key in DIRECT_CONTACT and kind not in {Kind.EMAIL, Kind.TEL}:
        exact = deterministic(field.metadata, profile.candidate)
        if not exact or exact.profile_key != key:
            raise Rejected(
                "Contact data requires an explicit matching field", Status.REVIEW
            )
    if proposal.review_required:
        raise Rejected("Mapping requires manual review", Status.REVIEW)
    value = resolve_value(profile.candidate, key)
    if value is None:
        raise Rejected("Profile value unavailable", Status.UNRESOLVED)
    if (
        format_faq_boolean
        and faq
        and isinstance(value, bool)
        and kind
        in {
            Kind.SELECT,
            Kind.RADIO,
            Kind.TEXT,
            Kind.TEXTAREA,
        }
    ):
        value = "Yes" if value else "No"
    return action_for_value(field, key, value, proposal.option_ids, faq=faq)


def action_for_value(
    field: Field,
    key: str,
    value: ProfileValue,
    option_ids: tuple[str, ...] = (),
    *,
    faq: bool = False,
) -> Action:
    """Convert an already locally validated fact to a compatible control operation."""
    kind = field.metadata.kind
    if kind == Kind.COMBOBOX:
        widget = field.descriptor["widget"]
        if not widget or isinstance(value, bool):
            raise Rejected("Profile value is incompatible with the combobox")
        if widget["mode"] == "search":
            if (
                not isinstance(value, str)
                or "\n" in value
                or "\r" in value
                or option_ids
            ):
                raise Rejected(
                    "Autocomplete requires one local search value and no preselected option"
                )
            return Action(field, Operation.COMBOBOX, WidgetSelection(value, None), key)
        if not field.metadata.options:
            raise Rejected(
                "Dropdown options are not available without interaction", Status.REVIEW
            )
        indices = choice_indices(field, value, option_ids)
        return Action(field, Operation.COMBOBOX, WidgetSelection(value, indices), key)
    if kind in {Kind.SELECT, Kind.MULTI_SELECT, Kind.RADIO}:
        indices = choice_indices(field, value, option_ids)
        return Action(
            field,
            Operation.CHECK if kind == Kind.RADIO else Operation.SELECT,
            indices,
            key,
        )
    if option_ids:
        raise Rejected("Options are not supported for this control")
    if kind == Kind.CHECKBOX:
        if not (faq and isinstance(value, bool)):
            raise Rejected(
                "Checkbox requires an exact approved yes/no answer", Status.REVIEW
            )
        return Action(field, Operation.CHECK, value, key)
    if (
        kind == Kind.EMAIL
        and key != ProfileKey.EMAIL
        or kind == Kind.TEL
        and key != ProfileKey.PHONE
    ):
        raise Rejected("Profile key is incompatible with this control")
    if isinstance(value, bool):
        raise Rejected("A yes/no answer cannot fill a text control")
    if isinstance(value, tuple):
        if kind != Kind.TEXTAREA:
            raise Rejected(
                "Multiple values require a multi-value or multiline control",
                Status.REVIEW,
            )
        value = "\n".join(value)
    if kind == Kind.NUMBER and not NUMBER.fullmatch(value):
        raise Rejected(
            "Number field requires an explicitly approved unitless number",
            Status.REVIEW,
        )
    if kind != Kind.TEXTAREA and any(char in value for char in "\r\n"):
        raise Rejected("Multiline value is incompatible with this field")
    return Action(field, Operation.FILL, value, key)
