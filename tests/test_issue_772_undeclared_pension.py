"""Issue #772: the reports say when a CPP or QPP pension is counted as 0 because the
document gives none, and when it is an estimate."""
import re

import pytest

from output_plugins import _html_code, _print_solvency_report
from test_issue_625_verdict_without_budget import _retired, reports  # noqa: F401

NONE_COUNTED = "No CPP or QPP pension is counted for"
ESTIMATED = r"pension of (the \w+(?: adult)?) is an estimate: \$([\d,]+) a month at age 65"


def _without_pay(doc):
    """Both adults are retired, and the document gives them no pay and no pension."""
    _retired(doc)
    for person in doc["people"]:
        if person["id"] in ("p1", "p2"):
            person["incomes"] = []
            person.pop("earnings_history", None)
            person.pop("entitlements", None)
    doc["decisions"]["income"] = []


def _declare(doc, person_id, amount):
    next(p for p in doc["people"] if p["id"] == person_id)["entitlements"] = {
        "cpp": {"estimated_monthly_at_65": amount, "as_of": "2026-01-01", "claim_age": 70}}


def _note(rows):
    notes = {row["solvency"]["public_pension"] for row in rows}
    assert len(notes) == 1
    return notes.pop()


def test_every_report_names_each_adult_without_a_pension(reports, capsys):  # noqa: F811
    rows, _, rendered = reports(change=_without_pay)
    # Without pay there is one income scenario, and the console compares scenarios.
    _print_solvency_report(rows)
    console = " ".join(capsys.readouterr().out.split())
    note = _note(rows)
    assert note.count(NONE_COUNTED) == 2
    assert f"{NONE_COUNTED} the primary adult" in note
    assert f"{NONE_COUNTED} the spouse" in note
    assert note.count("declare `entitlements.cpp`") == 1
    for name, text in {"console": console, **rendered}.items():
        assert (_html_code(note) if name == "HtmlReport" else note) in text, name


@pytest.mark.parametrize("amount", [0, 900])
def test_the_corrected_document_loses_the_sentence(reports, amount):  # noqa: F811
    def correct(doc):
        _without_pay(doc)
        _declare(doc, "p1", amount)
    note = _note(reports(change=correct)[0])
    assert "the primary adult" not in note
    assert f"{NONE_COUNTED} the spouse" in note

    def correct_both(doc):
        correct(doc)
        _declare(doc, "p2", amount)
    rows, console, rendered = reports(change=correct_both)
    assert _note(rows) is None
    for name, text in {"console": console, **rendered}.items():
        assert "CPP or QPP pension" not in text, name


def test_every_report_says_when_a_pension_is_an_estimate(reports):  # noqa: F811
    rows, console, rendered = reports(until_age=90)
    note = _note(rows)
    assert NONE_COUNTED not in note
    found = re.findall(ESTIMATED, note)
    assert [who for who, _ in found] == ["the primary adult", "the spouse"]
    paid = max(year["cpp_income"] for year in rows[0]["year_by_year"])
    assert paid == pytest.approx(
        12 * sum(float(amount.replace(",", "")) for _, amount in found), abs=12)
    for name, text in {"console": console, **rendered}.items():
        assert (_html_code(note) if name == "HtmlReport" else note) in text, name


def test_nobody_retired_means_no_sentence(reports):  # noqa: F811
    assert _note(reports(until_age=50)[0]) is None
