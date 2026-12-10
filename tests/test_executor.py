from pathlib import Path
from urllib.parse import urlsplit

import pytest

from job.config import http_origin, load_profile
from job.executor import execute
from job.extractor import extract
from job.mapper import deterministic
from job.pipeline import run_form
from job.schemas import Status
from job.validator import validate


def test_end_to_end_native_fill_and_approved_cv(page, fixture_url, approved_profile):
    results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    by_label = {result.label: result for result in results}
    assert [
        page.locator(selector).input_value()
        for selector in ("#first", "#last", "#email", "#phone")
    ] == ["Ada", "Przykładowa", "ada@example.invalid", "+48 000 000 000"]
    assert (
        page.locator("[name=question_17]").input_value()
        == approved_profile.candidate.linkedin
    )
    assert page.locator("textarea").input_value() == "pytest\nPostgreSQL"
    assert page.locator('[name="country"]').input_value() == "pl"
    assert page.locator('[name="arrangement"]').evaluate(
        "el => [...el.selectedOptions].map(o => o.value)"
    ) == ["r", "h"]
    assert page.locator('[name="schedule"][value="full"]').is_checked()
    assert page.locator('[name="eligible"]').is_checked()
    assert not page.locator('[name="consent"]').is_checked()
    assert page.locator('[name="cv"]').evaluate(
        "el => [...el.files].map(file => file.name)"
    ) == ["cv.pdf"]
    assert by_label["CV"].status == Status.VERIFIED
    assert page.locator("#number").input_value() == ""
    assert page.evaluate("window.submissions") == 0


def test_unapproved_cv_and_other_file_inputs_are_untouched(
    page, fixture_url, approved_profile
):
    page.locator("form").evaluate(
        "form => form.insertAdjacentHTML('beforeend', '<label>Photo <input type=file name=photo></label>')"
    )
    profile = load_profile(Path("examples/profile.example.yaml"))
    origin = http_origin(fixture_url)
    run_form(page, profile, origin, dry=False)
    assert page.locator('[name="cv"]').evaluate("el => el.files.length") == 0
    run_form(page, approved_profile, origin, dry=False)
    assert page.locator('[name="cv"]').evaluate("el => el.files.length") == 1
    assert page.locator('[name="photo"]').evaluate("el => el.files.length") == 0


def test_destination_changes_and_navigation_invalidate_actions(
    page, fixture_url, approved_profile
):
    field = next(
        field for field in extract(page).fields if field.metadata.label == "First name"
    )
    proposal = deterministic(field.metadata, approved_profile.candidate)
    action = validate(field, proposal, approved_profile)
    approved = {http_origin(fixture_url)}
    page.locator("form").evaluate("el => el.action = '/another-destination'")
    assert execute(page, action, approved_profile, approved)[0] == Status.REVIEW
    assert page.locator("#first").input_value() == ""
    page.goto(fixture_url.replace("127.0.0.1", "localhost"))
    assert execute(page, action, approved_profile, approved)[0] in {
        Status.REVIEW,
        Status.UNVERIFIED,
    }
    assert page.locator("#first").input_value() == ""


def test_unauthorized_frame_and_submitter_destination_fail_closed(
    page, fixture_url, approved_profile
):
    other = fixture_url.replace("127.0.0.1", "localhost")
    page.evaluate(
        "url => { const f = document.createElement('iframe'); f.src = url; document.body.append(f); }",
        other,
    )
    page.frame_locator("iframe").locator("#first").wait_for()
    page.locator('button[type="submit"]').evaluate(
        "(el, dest) => el.formAction = dest", other
    )
    requests = []
    results = run_form(
        page,
        approved_profile,
        http_origin(fixture_url),
        dry=False,
        approve=lambda origin: requests.append(origin) or False,
    )
    assert requests == [http_origin(other)]
    assert page.locator("#first").input_value() == ""
    assert page.frame_locator("iframe").locator("#first").input_value() == ""
    assert any(result.reason == "An origin is not authorized" for result in results)


def test_native_submit_navigation_cannot_send_application(
    page, fixture_url, approved_profile
):
    page.locator("#first").evaluate(
        "el => el.addEventListener('input', () => el.form.submit())"
    )
    sent = []

    def submitted(url):
        return urlsplit(url).path == "/submitted"

    def receipt(route):
        sent.append(route.request.method)
        route.fulfill(status=200, body="receipt")

    page.context.route(submitted, receipt)
    try:
        with page.expect_event(
            "requestfailed", predicate=lambda request: submitted(request.url)
        ):
            results = run_form(
                page, approved_profile, http_origin(fixture_url), dry=False
            )
        assert any(
            result.reason == "Navigation blocked during automation"
            for result in results
        )
        assert sent == []
    finally:
        page.context.unroute(submitted, receipt)


def test_custom_choices_are_committed_and_refresh_is_bounded(
    page, fixture_url, approved_profile
):
    results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    by_label = {result.label: result for result in results}
    for selector in ("#employment", "#custom-remote", "#custom-hybrid", "#krakow"):
        assert page.locator(selector).get_attribute("aria-selected") == "true"
    assert page.locator("#custom-onsite").get_attribute("aria-selected") == "false"
    assert page.locator("#city-combo").input_value() == "Kraków"
    assert page.locator("#available").input_value() == "Immediately"
    assert page.locator("#notice").input_value() == ""
    for label in ("Rodzaj umowy", "Work arrangement", "Miasto", "Availability"):
        assert by_label[label].status == Status.VERIFIED
    assert (
        by_label["Notice period"].reason
        == "The control changed after the refresh limit"
    )
    assert any(result.status == Status.UNSUPPORTED for result in results)
    assert page.evaluate("window.cvChanges") == 1
    assert page.evaluate("window.submissions") == 0


@pytest.mark.parametrize(
    "change, reason",
    [
        (
            "document.querySelector('#employment').textContent = 'Other contract'",
            "Dropdown options changed after inspection",
        ),
        (
            "el.setAttribute('aria-controls', 'unrelated')",
            "Combobox binding or destination changed",
        ),
    ],
)
def test_stale_options_and_unrelated_listboxes_are_not_clicked(
    page, fixture_url, approved_profile, change, reason
):
    page.locator("form").evaluate("""form => form.insertAdjacentHTML('beforeend',
        '<div id="unrelated" role="listbox"><div id="foreign" role="option" aria-selected="false">Employment contract</div></div>')""")
    page.locator("#contract-combo").evaluate(
        f"el => el.addEventListener('click', () => {{ {change}; }})"
    )
    results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    contract = next(result for result in results if result.label == "Rodzaj umowy")
    assert contract.reason == reason
    assert page.locator("#employment").get_attribute("aria-selected") == "false"
    assert page.locator("#foreign").get_attribute("aria-selected") == "false"
    assert page.locator("#available").count() == 0


def test_search_text_without_selected_option_is_not_verified(
    page, fixture_url, approved_profile
):
    page.locator("#city-options").evaluate(
        "list => list.addEventListener('click', event => event.stopImmediatePropagation(), true)"
    )
    results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    city = next(result for result in results if result.label == "Miasto")
    assert page.locator("#city-combo").input_value() == "Kraków"
    assert page.locator("#krakow").get_attribute("aria-selected") == "false"
    assert city.status == Status.UNVERIFIED


def test_dynamic_redirect_stops_before_writing_other_origin(
    page, fixture_url, approved_profile
):
    other = fixture_url.replace("127.0.0.1", "localhost")
    page.locator("#employment").evaluate(
        "(option, url) => option.addEventListener('click', () => location.assign(url))",
        other,
    )
    with page.expect_event(
        "requestfailed", predicate=lambda request: request.url == other
    ):
        results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    assert any(
        result.reason == "Navigation blocked during automation" for result in results
    )
    assert not any(
        result.label == "Availability" and result.status == Status.VERIFIED
        for result in results
    )


def test_visible_challenge_prevents_automation(page, fixture_url, approved_profile):
    page.locator("form").evaluate(
        "form => form.insertAdjacentHTML('beforeend', '<input type=password aria-label=Password>')"
    )
    results = run_form(page, approved_profile, http_origin(fixture_url), dry=False)
    assert results[0].status == Status.REVIEW
    assert "challenge" in results[0].reason
    assert page.locator("#first").input_value() == ""
    assert page.evaluate("window.cvChanges") == 0


def test_form_scope_and_frame_visibility_rechecked_before_writing(
    page, fixture_url, approved_profile
):
    page.evaluate(
        """url => {
        const frame = document.createElement('iframe');
        frame.src = url;
        document.body.append(frame);
    }""",
        fixture_url,
    )
    page.frame_locator("iframe").locator("#first").wait_for()
    fields = [f for f in extract(page).fields if f.metadata.label == "First name"]
    assert len(fields) == 2
    actions = [
        validate(
            f, deterministic(f.metadata, approved_profile.candidate), approved_profile
        )
        for f in fields
    ]
    page.locator("form button[type=submit]").evaluate(
        "el => el.textContent = 'Subscribe'"
    )
    page.locator("iframe").evaluate("el => el.hidden = true")
    for action in actions:
        status, _ = execute(page, action, approved_profile, {http_origin(fixture_url)})
        assert status == Status.REVIEW
    assert page.locator("#first").input_value() == ""
    assert page.frame_locator("iframe").locator("#first").input_value() == ""
