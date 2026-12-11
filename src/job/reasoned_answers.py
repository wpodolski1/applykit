"""Local proofs for model-selected interpretations. No inference or browser I/O."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field as Constraint

from .config import LoadedProfile
from .extractor import Field
from .schemas import MAX_SEMANTIC_FIELDS, Kind, Status, StrictModel
from .validator import Action, Rejected, action_for_value, eligibility, reliable_label


class ReasoningProposal(StrictModel):
    field_id: Annotated[str, Constraint(min_length=1, max_length=80)]
    operation: Literal[
        "residence",
        "contract",
        "salary",
        "arrangement",
        "schedule",
        "availability",
        "notice",
        "skill",
        "language",
        "draft",
        "abstain",
    ]
    evidence_key: Literal[
        "country",
        "city",
        "contract_type",
        "compensation",
        "work_arrangement",
        "employment_schedule",
        "availability",
        "notice_period",
        "skills",
        "programming_languages",
        "languages",
        "experience",
        "professional_interests",
        "none",
    ]


class ReasoningBatch(StrictModel):
    proposals: Annotated[
        list[ReasoningProposal], Constraint(max_length=MAX_SEMANTIC_FIELDS)
    ]


@dataclass(frozen=True, repr=False)
class Draft:
    text: str


def _text(text: str) -> str:
    # Preserve punctuation and negation (notably C++, C#, slash, and monetary units).
    return " ".join(text.replace("\u2019", "'").casefold().split())


def unqualified(field: Field) -> bool:
    """Never prove a predicate from a bounded label while discarding its qualifiers."""
    data = field.descriptor
    label = _text(data["label"])
    return label == _text(field.metadata.label) and all(
        not extra or _text(extra) == label
        for extra in (
            data["context"].strip(),
            data["placeholder"].strip(),
            data["title"].strip(),
        )
    )


LEGAL = re.compile(
    r"\b(?:visa|sponsor\w*|citizenship|nationality|work permit|right to work|eligible to work|authori[sz]\w* to work|pozwoleni\w*|obywatelstw\w*)\b",
    re.IGNORECASE,
)
_COUNTRIES = {
    "poland": "pl",
    "polska": "pl",
    "polsce": "pl",
    "germany": "de",
    "deutschland": "de",
    "france": "fr",
    "united kingdom": "gb",
    "spain": "es",
    "united states": "us",
}
_CONTRACTS = {
    "employment contract": "uop",
    "uop": "uop",
    "umowa o pracę": "uop",
    "employment contract (uop)": "uop",
    "b2b": "b2b",
    "b2b contract": "b2b",
}
_SALARY = re.compile(
    r"what are your salary expectations for (?:an? )?(?P<contract>uop|employment contract|b2b) "
    r"\((?:(?P<currency>[a-z]{3}) )?(?P<basis>gross|net) per (?P<period>hour|month|year)"
    r"(?: in (?P<trailing>[a-z]{3}))?\)"
)
_TOPIC = r"[\w+#.-]+(?: [\w+#.-]+){0,3}"


def _missing(key: str) -> Rejected:
    return Rejected(f"Missing confirmed profile information: {key}", Status.UNRESOLVED)


def _ambiguous() -> Rejected:
    return Rejected(
        "Ambiguous or unsupported question; no independent proof", Status.REVIEW
    )


def _key(proposal: ReasoningProposal, *allowed: str) -> None:
    if proposal.evidence_key not in allowed:
        raise Rejected(
            "Rejected reasoning proposal: evidence does not support this operation"
        )


def derive(
    field: Field, proposal: ReasoningProposal, profile: LoadedProfile
) -> Action | Draft:
    eligibility(field)
    meta, candidate = field.metadata, profile.candidate
    if meta.id != proposal.field_id:
        raise Rejected("Rejected reasoning proposal: stale field ID")
    if not reliable_label(field) or not unqualified(field):
        raise _ambiguous()
    if meta.kind not in {
        Kind.TEXT,
        Kind.TEXTAREA,
        Kind.NUMBER,
        Kind.SELECT,
        Kind.RADIO,
    }:
        raise Rejected("Unsupported contextual control", Status.REVIEW)
    q = _text(meta.label).removesuffix("*").strip().removesuffix("?").removesuffix(".")
    if LEGAL.search(q):
        raise _missing("exact approved FAQ")
    op = proposal.operation
    key = proposal.evidence_key
    value: str
    residence_keys = {
        "which country do you currently live in": "country",
        "what country are you based in": "country",
        "what city are you based in": "city",
        "w jakim mieście mieszkasz": "city",
        "w jakim kraju mieszkasz": "country",
    }
    if op == "residence" and q in residence_keys:
        _key(proposal, residence_keys[q])
        location = candidate.city if key == "city" else candidate.country
        if not location:
            raise _missing(key)
        value = location
    elif op == "residence":
        _key(proposal, "country", "city")
        match = re.fullmatch(
            r"(?:this is a ([\w ]+)-based position\. )?(?:are you (?:currently )?(?:based|located|living)|do you (?:currently )?(?:live|reside)) (in|outside) ([\w ]+)",
            q,
        )
        if not match:
            raise _ambiguous()
        _key(proposal, "country")
        prefix, relation, subject = match.groups()
        asked = _COUNTRIES.get(subject)
        if not asked or (prefix and _COUNTRIES.get(prefix) != asked):
            raise _ambiguous()
        residence = _COUNTRIES.get(_text(candidate.country or ""))
        if not residence:
            raise _missing("unambiguous country of current residence")
        value = "Yes" if (residence == asked) == (relation == "in") else "No"
    elif op == "contract":
        _key(proposal, "contract_type")
        match = re.fullmatch(
            r"are you open to (?:an? )?(.+?)(?: collaboration model)?", q
        )
        requested = _CONTRACTS.get(match[1]) if match else None
        if not requested:
            raise _ambiguous()
        if not candidate.contract_type:
            raise _missing(key)
        if _CONTRACTS.get(_text(candidate.contract_type)) != requested:
            raise Rejected(
                "Contract preference does not confirm willingness", Status.REVIEW
            )
        value = "Yes"
    elif op == "salary":
        _key(proposal, "compensation")
        match = _SALARY.fullmatch(q)
        if not match or (match["currency"] and match["trailing"]):
            raise _ambiguous()
        currency = match["currency"] or match["trailing"]
        if not currency:
            raise Rejected("Question does not specify a currency", Status.REVIEW)
        pay = candidate.compensation
        if not pay or not pay.basis or not pay.contract_type:
            raise _missing(
                "compensation amount, currency, period, basis and contract_type"
            )
        contract = _CONTRACTS[match["contract"]]
        if (
            pay.currency.lower(),
            pay.basis,
            pay.period,
            _CONTRACTS.get(_text(pay.contract_type)),
        ) != (currency, match["basis"], match["period"], contract) or (
            candidate.contract_type
            and _CONTRACTS.get(_text(candidate.contract_type)) != contract
        ):
            raise Rejected(
                "Compensation terms do not match the confirmed profile", Status.REVIEW
            )
        value = format(Decimal(str(pay.amount)).normalize(), "f")
    elif op in {"arrangement", "schedule"}:
        if op == "arrangement":
            _key(proposal, "work_arrangement")
            match = re.fullmatch(r"are you open to (remote|hybrid|onsite) work", q)
            preferences = candidate.work_arrangement
        else:
            _key(proposal, "employment_schedule")
            match = re.fullmatch(r"are you open to (full-time|part-time) work", q)
            preferences = candidate.employment_schedule
        if not match:
            raise _ambiguous()
        if match[1] not in preferences:
            raise _missing(f"{key} for the requested option")
        value = "Yes"
    elif op in {"availability", "notice"}:
        if op == "availability":
            _key(proposal, "availability")
            forms = {
                "when can you start",
                "when are you available to start",
                "when would you be able to start",
                "when are you available",
                "what is your earliest possible start date",
                "what's your earliest possible start date",
                "what is your earliest start date",
                "what's your earliest start date",
                "what is your possible start date",
                "what is your available start date",
                "earliest possible start date",
                "earliest start date",
                "od kiedy możesz rozpocząć pracę",
                "od kiedy możesz rozpocząć współpracę",
                "kiedy możesz rozpocząć pracę",
                "kiedy możesz rozpocząć współpracę",
                "kiedy możesz zacząć",
                "kiedy możesz zacząć pracę",
                "od kiedy jesteś dostępny",
                "od kiedy jesteś dostępna",
                "od kiedy jesteś dostępny/a",
                "jaka jest najwcześniejsza możliwa data rozpoczęcia pracy",
                "najwcześniejsza możliwa data rozpoczęcia pracy",
            }
            fact = candidate.availability
        else:
            _key(proposal, "notice_period")
            forms = {
                "what is your notice period",
                "what's your notice period",
                "what is your current notice period",
                "how long is your notice period",
                "jaki jest twój okres wypowiedzenia",
                "jaki masz okres wypowiedzenia",
                "ile wynosi twój okres wypowiedzenia",
            }
            fact = candidate.notice_period
        if q not in forms:
            raise _ambiguous()
        if not fact:
            raise _missing(key)
        value = fact
    elif op == "language":
        _key(proposal, "languages")
        match = re.fullmatch(r"what is your (\w+) (?:language )?proficiency", q)
        if not match:
            raise _ambiguous()
        levels = {
            _text(item.proficiency): item.proficiency
            for item in candidate.languages
            if _text(item.name) == match[1]
        }
        if len(levels) != 1:
            raise _missing("unambiguous language proficiency")
        value = next(iter(levels.values()))
    elif op in {"skill", "draft"}:
        if q == "why are you interested in this role" and op == "draft":
            _key(proposal, "professional_interests")
            if not candidate.professional_interests:
                raise _missing("professional_interests or an approved motivation FAQ")
            return Draft(
                "My professional interests include "
                + ", ".join(candidate.professional_interests)
                + "."
            )
        match = re.fullmatch(
            rf"(?:do you have experience with ({_TOPIC})|describe your ({_TOPIC}) experience)",
            q,
        )
        if not match:
            raise _ambiguous()
        topic = match[1] or match[2]
        if match[2] and op != "draft":
            raise Rejected(
                "An open-ended answer requires a reviewed draft", Status.REVIEW
            )
        _key(proposal, "skills", "programming_languages", "experience")
        if key == "experience":
            # Keep complete confirmed statements; a keyword in prose does not prove a positive answer.
            if op != "draft":
                raise _ambiguous()
            pattern = re.compile(rf"(?<!\w){re.escape(topic)}(?![\w+#])", re.IGNORECASE)
            facts = [
                e.details
                for e in candidate.experience
                if e.details and pattern.search(e.details)
            ]
            if not facts:
                raise _missing("relevant experience details")
            return Draft(" ".join(facts))
        skills = (
            candidate.skills if key == "skills" else candidate.programming_languages
        )
        skill = next((item for item in skills if _text(item) == topic), None)
        if not skill:
            raise _missing(f"confirmed {key} entry")
        if op == "draft":
            return Draft(f"My listed skills include {skill}.")
        value = "Yes"
    else:
        raise _ambiguous()
    option_ids = ()
    if meta.kind in {Kind.SELECT, Kind.RADIO}:
        # Normalizing punctuation alone could turn -15000 into 15000 or C1+ into C1.
        names = {_text(value)}
        if value in {"Yes", "No"}:
            names.add("tak" if value == "Yes" else "nie")
        option_ids = tuple(
            option.id
            for option, raw in zip(
                meta.options, field.descriptor["options"], strict=True
            )
            if not option.disabled and _text(raw["label"]) in names
        )
        if len(option_ids) != 1:
            raise Rejected("No unique option matches the derived answer", Status.REVIEW)
    return action_for_value(field, key, value, option_ids)
