from pathlib import Path

from job.config import load_profile
from job.pipeline import dry_run, print_report


def state(page):
    return page.locator("form").evaluate("""form => ({
        values: Array.from(form.elements, el => [el.value, el.checked, el.files?.length]),
        submissions: window.submissions,
        expanded: form.querySelector('[role=combobox]').getAttribute('aria-expanded')
    })""")


def test_dry_run_reports_mapping_without_mutating_fixture(page, capsys):
    before = state(page)
    profile = load_profile(Path("examples/profile.example.yaml"))
    print_report(dry_run(page, profile.candidate))
    out = capsys.readouterr().out
    assert "First name → first_name: proposed" in out
    assert "Years after graduation: unresolved" in out
    assert "Rodzaj umowy: unsupported" in out
    assert profile.candidate.email not in out
    assert "previous@example.invalid" not in out
    assert state(page) == before
    assert before["submissions"] == 0
