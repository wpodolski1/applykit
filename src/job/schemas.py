from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, hide_input_in_errors=True, frozen=True
    )


class Language(StrictModel):
    name: Text
    proficiency: Text


class Experience(StrictModel):
    employer: Text
    title: Text
    details: Text | None = None


class Education(StrictModel):
    institution: Text
    qualification: Text


class Compensation(StrictModel):
    amount: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
    period: Literal["hour", "month", "year"]
    basis: Literal["gross", "net"] | None = None
    contract_type: Text | None = None


class CV(StrictModel):
    path: Text
    approved: bool = False


class FAQ(StrictModel):
    question: Text
    answer: Text | bool
    approved: bool = False


class Candidate(StrictModel):
    first_name: Text | None = None
    last_name: Text | None = None
    email: Text | None = None
    phone: Text | None = None
    address: Text | None = None
    postal_code: Text | None = None
    country: Text | None = None
    city: Text | None = None
    linkedin: Text | None = None
    github: Text | None = None
    programming_languages: list[Text] = Field(default_factory=list)
    skills: list[Text] = Field(default_factory=list)
    professional_interests: list[Text] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    availability: Text | None = None
    notice_period: Text | None = None
    contract_type: Text | None = None
    compensation: Compensation | None = None
    work_arrangement: list[Literal["remote", "hybrid", "onsite"]] = Field(
        default_factory=list
    )
    employment_schedule: list[Literal["full-time", "part-time"]] = Field(
        default_factory=list
    )
    cv: CV | None = None
    faq: dict[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")], FAQ] = (
        Field(default_factory=dict)
    )


class ProfileKey(StrEnum):
    FIRST_NAME = "first_name"
    LAST_NAME = "last_name"
    EMAIL = "email"
    PHONE = "phone"
    ADDRESS = "address"
    POSTAL_CODE = "postal_code"
    COUNTRY = "country"
    CITY = "city"
    LINKEDIN = "linkedin"
    GITHUB = "github"
    PROGRAMMING_LANGUAGES = "programming_languages"
    SKILLS = "skills"
    LANGUAGES = "languages"
    EDUCATION = "education"
    EXPERIENCE = "experience"
    AVAILABILITY = "availability"
    NOTICE_PERIOD = "notice_period"
    CONTRACT_TYPE = "contract_type"
    COMPENSATION = "compensation"
    WORK_ARRANGEMENT = "work_arrangement"
    EMPLOYMENT_SCHEDULE = "employment_schedule"


type ProfileValue = str | bool | tuple[str, ...]


def resolve_value(profile: Candidate, key: str) -> ProfileValue | None:
    if key.startswith("faq."):
        entry = profile.faq.get(key[4:])
        return entry.answer if entry and entry.approved else None
    if key not in ProfileKey._value2member_map_:
        return None
    match key:
        case ProfileKey.LANGUAGES:
            return (
                tuple(f"{item.name}: {item.proficiency}" for item in profile.languages)
                or None
            )
        case ProfileKey.EDUCATION:
            return (
                tuple(
                    f"{item.institution}: {item.qualification}"
                    for item in profile.education
                )
                or None
            )
        case ProfileKey.EXPERIENCE:
            return (
                tuple(
                    ": ".join(
                        part
                        for part in (item.employer, item.title, item.details)
                        if part
                    )
                    for item in profile.experience
                )
                or None
            )
        case ProfileKey.COMPENSATION:
            item = profile.compensation
            return f"{item.amount:g} {item.currency}/{item.period}" if item else None
        case _:
            value = getattr(profile, key)
            if isinstance(value, list):
                return tuple(value) or None
            return value


class Kind(StrEnum):
    TEXT = "text"
    EMAIL = "email"
    TEL = "tel"
    NUMBER = "number"
    TEXTAREA = "textarea"
    SELECT = "select"
    MULTI_SELECT = "multi-select"
    RADIO = "radio"
    CHECKBOX = "checkbox"
    FILE = "file"
    COMBOBOX = "combobox"
    UNSUPPORTED = "unsupported"


class Option(StrictModel):
    id: str
    label: str
    disabled: bool


class FieldMetadata(StrictModel):
    id: str
    label: str
    placeholder: str
    context: str
    kind: Kind
    required: bool
    options: tuple[Option, ...]


class MappingProposal(StrictModel):
    field_id: Annotated[str, Field(min_length=1, max_length=80)]
    profile_key: Annotated[str, Field(min_length=1, max_length=80)]
    option_ids: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=80)], ...],
        Field(strict=False, max_length=40),
    ] = ()
    review_required: bool = True


MAX_SEMANTIC_FIELDS = 12


class MappingBatch(StrictModel):
    mappings: Annotated[list[MappingProposal], Field(max_length=MAX_SEMANTIC_FIELDS)]


class Status(StrEnum):
    PROPOSED = "proposed"
    VERIFIED = "verified"
    FAILED = "validation failure"
    UNVERIFIED = "unverified"
    UNRESOLVED = "unresolved"
    UNSUPPORTED = "unsupported"
    REVIEW = "manual review"


class FieldResult(StrictModel):
    field_id: str
    label: str
    status: Status
    profile_key: str | None = None
    reason: str = ""
    source: Literal["deterministic", "semantic", "contextual", "draft"] | None = None
    draft: str | None = Field(default=None, exclude=True, repr=False)
