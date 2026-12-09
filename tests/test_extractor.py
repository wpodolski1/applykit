from job.extractor import extract
from job.schemas import Kind


def test_form_metadata_options_and_identity(page, fixture_url):
    snapshot = extract(page)
    by_label = {field.metadata.label: field for field in snapshot.fields}
    first = by_label["First name"]
    assert first.metadata.required
    assert first.metadata.kind == Kind.TEXT
    assert (
        first.descriptor["destination"] == fixture_url.rsplit("/", 1)[0] + "/submitted"
    )
    assert first.top_origin == first.frame_origin == fixture_url.rsplit("/", 1)[0]
    assert by_label["Nazwisko"].metadata.kind == Kind.TEXT
    radio = by_label["Wymiar etatu"].metadata
    assert radio.kind == Kind.RADIO
    assert [option.label for option in radio.options] == ["Pełny etat", "Part-time"]
    assert by_label["Rodzaj umowy"].metadata.kind == Kind.COMBOBOX
    assert by_label["Unsupported control"].metadata.kind == Kind.UNSUPPORTED
    email = by_label["Email"].metadata
    assert "previous@example.invalid" not in email.model_dump_json()
    next_ids = {field.metadata.id for field in extract(page).fields}
    assert not next_ids.intersection(field.metadata.id for field in snapshot.fields)
