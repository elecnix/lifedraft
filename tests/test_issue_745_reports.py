"""Issue #745: what the reports say of a bill that the pay might have paid.

A working couple declares no living costs, so nobody knows what is left of its pay, and the
savings pay the interest that its full line of credit had no room for. When the savings run
out, the household may still be able to pay. No report may call it insolvent.
"""
from datetime import date
from types import SimpleNamespace

import pytest

import simulate
import sweep
from calculator_household import START, household, run
from liquidation_waterfall import summarize_solvency, unchecked_reason
from output_plugins import _print_income_scenario_report
from ranking import RankedRow
from runway import compute_runway, format_runway
from test_issue_745_line_interest import (
    LIMIT, jobs_end, line, mortgage, savings, spend, trip_that_draws, undeclared)

MORTGAGE_LEFT_OUT = "Other payments such as a mortgage's were left out."


def years_of(*loans, saved, last_pay=None, trip=LIMIT, years=4):
    doc = savings(undeclared(household(loans=loans)), saved)
    if last_pay is not None:
        jobs_end(doc, last_pay)
    return list(run(spend(doc, trip_that_draws(trip)), years=years).values())


@pytest.fixture(scope="module")
def may_have_paid():
    """No savings: 7,000 of interest is unpaid in 2027, with 150,000 of pay after tax."""
    years = years_of(line(), saved=0)
    assert [r.ruined for r in years] == [False, True, True, True]
    assert years[1].after_tax_income > 100_000
    return years


@pytest.fixture(scope="module")
def ran_out():
    """The same household without any pay after 2026."""
    years = years_of(line(), saved=0, last_pay=START)
    assert years[1].ruined and years[1].after_tax_income <= 0
    return years


def report(years, capsys):
    row = {"strategy": "balanced", "deduct_later": False, "net_benefit": 123_456.0,
           "solvency": summarize_solvency(years),
           "runway": compute_runway(years, start_year=START).to_dict()}
    _print_income_scenario_report([
        {**row, "income_scenario_id": name, "income_scenario_label": name}
        for name in ("as declared", "another")])
    return " ".join(capsys.readouterr().out.split())


def test_a_household_that_may_have_paid_is_not_called_insolvent(may_have_paid, capsys):
    text = report(may_have_paid, capsys)
    assert "INSOLVENT" not in text and "NOT ACHIEVABLE" not in text
    assert "exhausted EVERY source" not in text
    assert text.count("NOT A FIRM ANSWER: your living costs aren't in the document") == 2
    assert text.count("$21,000 is unpaid once savings and credit are used up. Your pay "
                      "wasn't counted and may have covered it.") == 2


def test_a_household_without_pay_is_still_called_insolvent(ran_out, capsys):
    text = report(ran_out, capsys)
    assert text.count("INSOLVENT") == text.count("exhausted EVERY source") == 2
    assert "NOT A FIRM ANSWER" not in text


def test_each_plan_of_compare_scenarios_says_whether_it_is_firm(
        may_have_paid, ran_out, capsys):
    def said(years):
        solvency = summarize_solvency(years)
        result = {"solvency": solvency, "ruined": solvency["ruined"]}
        row = RankedRow(rank=1, score=0.0, exhausted=False, result=result)
        simulate._print_top_plan_warning(SimpleNamespace(rows=[row]))
        return (simulate._solvency_verdict(result), simulate._plan_warnings(row),
                capsys.readouterr().out.splitlines()[0].split(" from year")[0])
    assert said(may_have_paid) == (
        "maybe", "  ⚠ obligations may go unpaid",
        "  ⚠ The plan ranked first may leave obligations unpaid")
    assert said(ran_out) == (
        "yes", "  ⚠ obligations go unpaid",
        "  ⚠ The plan ranked first leaves obligations unpaid")


def test_a_single_figure_says_whether_it_is_firm(may_have_paid, ran_out):
    def said(years):
        runway = compute_runway(years, start_year=START, shock_date=date(START, 1, 1))
        row = {"plan_solvency_engaged": True, "plan_ruined": True, "plan_first_ruin_year": 2,
               "plan_solvency_unchecked_reason": unchecked_reason(years)}
        return format_runway(runway.to_dict()), sweep._ruined_cell(row, "plan")
    runway, cell = said(may_have_paid)
    assert runway.endswith("(interp, not firm)") and cell == "YES (yr 2, not firm)"
    runway, cell = said(ran_out)
    assert runway.endswith("(interp, costs missing)") and cell == "YES (yr 2, costs missing)"


@pytest.mark.parametrize("ages, text", [
    ([(60, True), (65, True)], "ruined at the largest swept value"),
    ([(60, True), (65, False)], "earliest solvent 65, after-tax estate $1,000")])
def test_the_earliest_age_that_works_says_whether_it_is_firm(
        may_have_paid, ran_out, ages, text):
    """The largest ruined age decides it. Every plan that stops earlier is ruined too."""
    def frontier(at_the_largest, before):
        largest = max(age for age, ruined in ages if ruined)
        rows = [{"value": age, **{f"{who}_{key}": value for who in ("plan", "winner")
                                  for key, value in (
            ("solvency_engaged", True), ("ruined", ruined), ("after_tax_estate", 1_000.0),
            ("solvency_unchecked_reason", None if not ruined else unchecked_reason(
                at_the_largest if age == largest else before)))}}
            for age, ruined in [(55, True), *ages]]
        return sweep.format_frontier("retirement_age.p1", rows).splitlines()[1]
    assert frontier(may_have_paid, before=ran_out) == f"  plan: {text} (not a firm answer)"
    assert frontier(ran_out, before=may_have_paid) == f"  plan: {text}"


def test_the_reason_says_that_the_mortgage_was_left_out():
    """20,000 in each account pays the interest until 2031. The mortgage's payments
    are charged in no year after 2026."""
    trip = LIMIT - 13_500
    left_out, no_mortgage = (
        years_of(*loans, line(), saved=20_000, last_pay=2028, trip=amount, years=9)
        for loans, amount in (((mortgage(300_000),), trip), ((), LIMIT)))
    for years in (left_out, no_mortgage):
        ruin = next(i for i, r in enumerate(years) if r.ruined)
        assert ruin > 2 and all(r.only_bills_checked for r in years[1:ruin])
        assert unchecked_reason(years).endswith(f"get a firm answer. {MORTGAGE_LEFT_OUT}")


def test_the_reason_names_a_year_that_had_pay(may_have_paid):
    """The jobs stop at the end of 2026 and start again in 2028."""
    doc = savings(undeclared(household(loans=[line()])), 5_000)
    for person in doc["people"]:
        person["incomes"] = [part for income in person.get("incomes", ()) for part in (
            {**income, "to": "2026-12-31"}, {**income, "from": "2028-01-01"})]
    years = list(run(spend(doc, trip_that_draws(LIMIT)), years=4).values())
    assert years[1].line_interest_bill > 0 and years[1].after_tax_income <= 0
    assert "of interest that your line of credit had no room for in projection year 3" in (
        unchecked_reason(years))
    assert "in projection year 2" in unchecked_reason(may_have_paid)
