"""One read-only planning pass. The model never receives graph state or handles."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import ValidationError

from .config import LoadedProfile
from .extractor import Field
from .mapper import KEY_BY_LABEL, deterministic, normalized
from .ollama_mapping import MappingUnavailable
from .reasoned_answers import (
    LEGAL,
    Draft,
    ReasoningBatch,
    ReasoningProposal,
    derive,
    unqualified,
)
from .schemas import (
    MAX_SEMANTIC_FIELDS,
    Candidate,
    FieldMetadata,
    Kind,
    MappingProposal,
    Status,
)
from .validator import (
    Action,
    Rejected,
    eligibility,
    reliable_label,
    required_origins,
    validate,
)

type Reasoner = Callable[[list[FieldMetadata], Candidate], list[ReasoningProposal]]
type Decision = Action | Draft | Rejected


@dataclass(frozen=True)
class Inputs:
    fields: dict[str, Field]
    profile: LoadedProfile
    reasoner: Reasoner


class Plan(TypedDict):
    pending: list[str]
    direct: dict[str, MappingProposal | None]
    interpretations: dict[str, ReasoningProposal]
    decisions: dict[str, Decision]


def _route_fields(state: Plan, runtime: Runtime[Inputs]) -> Plan:
    direct: dict[str, MappingProposal | None] = {}
    pending: list[str] = []
    decisions: dict[str, Decision] = {}
    candidate = runtime.context.profile.candidate
    for fid, field in runtime.context.fields.items():
        meta = field.metadata
        try:
            eligibility(field)
            required_origins(field)
            proposal = deterministic(meta, candidate)
            if proposal and proposal.profile_key == "compensation":
                raise Rejected(
                    "Question does not specify compensation terms", Status.REVIEW
                )
            if proposal or meta.kind == Kind.FILE:
                if proposal and proposal.profile_key.startswith("faq."):
                    entry = candidate.faq[proposal.profile_key[4:]]
                    if (
                        not unqualified(field)
                        or entry.question.strip().casefold()
                        != meta.label.strip().casefold()
                    ):
                        raise Rejected(
                            "Ambiguous approved FAQ wording or qualifiers",
                            Status.REVIEW,
                        )
                direct[fid] = proposal
            elif not reliable_label(field):
                raise Rejected(
                    "Indirect label needs an exact text-field match", Status.REVIEW
                )
            elif not unqualified(field):
                raise Rejected(
                    "Ambiguous question with additional qualifiers", Status.REVIEW
                )
            elif (
                any(
                    f.approved and normalized(f.question) == normalized(meta.label)
                    for f in candidate.faq.values()
                )
                or normalized(meta.label) in KEY_BY_LABEL
            ):
                raise Rejected(
                    "Ambiguous or conflicting direct mappings", Status.REVIEW
                )
            elif LEGAL.search(meta.label):
                raise Rejected(
                    "Missing confirmed profile information: exact approved FAQ",
                    Status.UNRESOLVED,
                )
            elif meta.kind not in {
                Kind.TEXT,
                Kind.TEXTAREA,
                Kind.NUMBER,
                Kind.SELECT,
                Kind.RADIO,
            }:
                raise Rejected("Unsupported contextual control", Status.REVIEW)
            elif len(pending) == MAX_SEMANTIC_FIELDS:
                raise Rejected("Contextual question batch limit reached", Status.REVIEW)
            else:
                pending.append(fid)
        except Rejected as error:
            decisions[fid] = error
    return {**state, "direct": direct, "pending": pending, "decisions": decisions}


def _interpret(state: Plan, runtime: Runtime[Inputs]) -> Plan:
    ctx = runtime.context
    pending = state["pending"]
    decisions = state["decisions"].copy()
    accepted = {}
    try:
        raw = ctx.reasoner(
            [ctx.fields[fid].metadata for fid in pending], ctx.profile.candidate
        )
        batch = ReasoningBatch(proposals=raw)
        if any(p.field_id not in pending for p in batch.proposals):
            raise Rejected("Rejected reasoning batch: unknown field ID")
        for p in batch.proposals:
            if p.field_id in accepted:
                decisions[p.field_id] = Rejected(
                    "Rejected conflicting reasoning proposals"
                )
            accepted[p.field_id] = p
        for fid in pending:
            if fid not in accepted:
                decisions[fid] = Rejected(
                    "No supported interpretation; review the question", Status.REVIEW
                )
    except (ValidationError, MappingUnavailable, TimeoutError, Rejected) as error:
        if isinstance(error, MappingUnavailable):
            message = str(error)
        elif isinstance(error, TimeoutError):
            message = "Ollama request timed out"
        else:
            message = "Rejected reasoning batch: invalid structure or field ID"
        decisions.update({fid: Rejected(message, Status.REVIEW) for fid in pending})
    return {**state, "interpretations": accepted, "decisions": decisions}


def _validate(state: Plan, runtime: Runtime[Inputs]) -> Plan:
    ctx = runtime.context
    decisions = state["decisions"].copy()
    for fid, field in ctx.fields.items():
        if fid in decisions:
            continue
        try:
            if fid in state["direct"]:
                decisions[fid] = validate(
                    field, state["direct"][fid], ctx.profile, format_faq_boolean=True
                )
            else:
                decisions[fid] = derive(
                    field, state["interpretations"][fid], ctx.profile
                )
        except Rejected as error:
            decisions[fid] = error
    return {**state, "decisions": decisions}


_GRAPH = (
    StateGraph(Plan, context_schema=Inputs)
    .add_node("classify", _route_fields)
    .add_node("interpret", _interpret)
    .add_node("validate", _validate)
    .add_edge(START, "classify")
    .add_conditional_edges(
        "classify",
        lambda s: "interpret" if s["pending"] else "validate",
        ["interpret", "validate"],
    )
    .add_edge("interpret", "validate")
    .add_edge("validate", END)
    .compile(checkpointer=False, debug=False)
)


def plan_pass(
    fields: tuple[Field, ...], profile: LoadedProfile, reasoning: Reasoner
) -> Plan:
    ctx = Inputs({f.metadata.id: f for f in fields}, profile, reasoning)
    with tracing_context(enabled=False):
        initial: Plan = {
            "pending": [],
            "direct": {},
            "decisions": {},
            "interpretations": {},
        }
        return _GRAPH.invoke(
            initial, {"recursion_limit": 5}, context=ctx, version="v2"
        ).value
