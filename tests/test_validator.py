from pathlib import Path

import pytest

from job.config import load_profile
from job.extractor import extract
from job.mapper import deterministic
from job.schemas import MappingProposal, Status
from job.validator import Rejected, collect_proposals, validate


def test_unknown_stale_and_conflicting_assignments(page):
    profile = load_profile(Path("examples/profile.example.yaml"))
    field = next(
        field for field in extract(page).fields if field.metadata.label == "First name"
    )
    good = deterministic(field.metadata, profile.candidate)
    assert good is not None
    stale = good.model_copy(update={"field_id": "previous-snapshot"})
    rejected = good.model_copy(update={"profile_key": "cv.path"})
    with pytest.raises(Rejected, match="stale"):
        validate(field, stale, profile)
    with pytest.raises(Rejected, match="not approved"):
        validate(field, rejected, profile)
    assert collect_proposals([good, good, stale], {good.field_id}) == (
        {},
        {good.field_id},
        True,
    )
    with pytest.raises(Rejected, match="manual review"):
        validate(field, good.model_copy(update={"review_required": True}), profile)


def test_invalid_option_and_consent_cannot_be_authorized_by_mapping(page):
    profile = load_profile(Path("examples/profile.example.yaml"))
    fields = {field.metadata.label: field for field in extract(page).fields}
    country = fields["Kraj"]
    proposal = MappingProposal(
        field_id=country.metadata.id,
        profile_key="country",
        option_ids=("invented",),
        review_required=False,
    )
    with pytest.raises(Rejected, match="do not match"):
        validate(country, proposal, profile)
    consent = fields["Zgoda na przetwarzanie danych osobowych"]
    with pytest.raises(Rejected, match="always manual") as failure:
        validate(
            consent,
            proposal.model_copy(update={"field_id": consent.metadata.id}),
            profile,
        )
    assert failure.value.status == Status.REVIEW
