"""Issue #740: a line of credit secured by the home lends only what the home can secure.

Together, the debts on the home can't pass 80% of its value of the year. A draw stops
there, and the rest of the bill comes from the next source. Amounts are calculated by hand
on the household of ``calculator_household``. Its pay covers its bills except one trip.
"""
from dataclasses import replace

import pytest

from calculator_household import config, household, money, run
from test_issue_725_charge_check_follows_the_home_value import _household, _over, _run
from test_issue_745_line_interest import (
    LIMIT, line, mortgage, savings, spend, trip_that_draws, undeclared)
from trajectory_invariants import run_invariant, run_path_ctx

STEPS = pytest.mark.parametrize("step", ["yearly", "monthly"])
CHARGE = "total_secured_debt_within_charge_limit"
HOME_EQUITY = 330_000


def two_lines(*, rate=-0.10, secured=True, limit=LIMIT):
    """330,000 is owed on a home-equity line, and the other line is empty. The home is worth
    650,000 and loses 10% a year, so 80% of it is 341,172 in 2030."""
    home_equity = {**line(HOME_EQUITY), "id": "home_equity", "kind": "heloc",
                   "balance": money(HOME_EQUITY), "readvanceable": False,
                   "capitalize_interest": False,
                   "deductibility": {"investment_portion": 0.0, "personal_portion": 1.0}}
    doc = undeclared(household(loans=[home_equity, line(limit, secured=secured)]))
    doc["properties"][0]["appreciation_rate"] = rate
    return doc


def trip(doc, short, year=2030):
    return spend(doc, trip_that_draws(short), year)


@STEPS
def test_a_draw_stops_at_80_percent_and_the_savings_pay_the_rest(step):
    """The trip is 50,000 more than the pay. The home can secure 11,172 more."""
    secured = run(trip(two_lines(), 50_000), years=5, time_step=step)[2030]
    unsecured = run(trip(two_lines(secured=False), 50_000), years=5, time_step=step)[2030]
    assert secured.credit_facility_balance == pytest.approx(11_172)
    assert unsecured.credit_facility_balance == pytest.approx(50_000)
    assert unsecured.total_tfsa - secured.total_tfsa == pytest.approx(50_000 - 11_172)
    assert secured.solvency_shortfall == pytest.approx(secured.solvency_covered)


def test_a_draw_that_fits_is_the_same_as_before():
    """The home keeps its value, so 190,000 more can be secured."""
    for secured in (True, False):
        year = run(trip(two_lines(rate=0.0, secured=secured), 50_000), years=5)[2030]
        assert year.credit_facility_balance == pytest.approx(50_000)


def test_a_home_that_already_owes_too_much_lends_nothing():
    """80% of the home is 307,055 in 2031, less than the home-equity line."""
    assert run(trip(two_lines(), 50_000, 2031), years=6)[2031].credit_facility_balance == 0


def test_what_the_line_cannot_lend_is_unpaid_without_savings():
    year = run(trip(savings(two_lines(), 0), 50_000), years=5)[2030]
    assert year.ruined and year.credit_facility_balance == pytest.approx(11_172)
    assert year.solvency_shortfall - year.solvency_covered == pytest.approx(50_000 - 11_172)


def test_the_65_percent_does_not_bind_this_line():
    """65% of the home is 422,500, and 80% is 520,000."""
    doc = undeclared(household(loans=[line(500_000)]))
    assert run(trip(doc, 500_000, 2026), years=1)[2026].credit_facility_balance == (
        pytest.approx(500_000))


@STEPS
def test_the_interest_with_no_room_is_not_borrowed_on_the_same_line(step):
    """The home of #745's test. Its line had no room for the interest from 2028 on, and
    the cash check drew that interest from the same line."""
    doc = undeclared(household(loans=[mortgage(400_000), line()]))
    doc["properties"][0]["appreciation_rate"] = -0.10
    years = run(spend(doc, trip_that_draws(50_000)), years=4, time_step=step)
    owed = years[2027].credit_facility_balance
    for year in (2028, 2029):
        assert years[year].line_interest_bill == pytest.approx(owed * 0.07)
        assert years[year].credit_facility_balance == pytest.approx(owed)


@pytest.mark.parametrize("readvance", [False, True])
@pytest.mark.parametrize("rate", [-0.05, -0.02, 0.0, 0.03])
def test_no_new_loan_passes_the_limit_of_its_year(rate, readvance):
    """Interest, repaid principal borrowed again, and a draw every year, on one home."""
    cfg, _ = _household("secured line of credit", rate)
    cfg = replace(cfg, credit_facility_limit=100_000, expense_segments=[
        {**cfg.expense_segments[0], "amount": 150_000, "to": "2036-01-01"}])
    results = _run(cfg, readvance)
    over = _over(cfg, results, 0.80)
    assert over or rate > -0.05
    rises = [cfg.start_year + i for i in range(1, 10) if any(
        getattr(results[i], debt) > getattr(results[i - 1], debt) + 0.01
        for debt in ("heloc_balance", "credit_facility_balance"))]
    assert rises and not set(over) & set(rises)


def test_the_yearly_check_stops_a_draw_over_the_limit_and_nothing_else():
    """The engine's own years, with the line raised in 2031, when the home can secure less
    than what is owed. An old debt alone doesn't stop the run."""
    doc = trip(two_lines(), 50_000)
    results = list(run(doc, years=6).values())
    ctx = run_path_ctx(config(doc, 6))
    assert results[5].credit_facility_balance == results[4].credit_facility_balance > 0
    assert results[5].line_interest_bill > 0
    assert run_invariant(CHARGE, results, ctx) == []
    drawn = [*results[:5], replace(
        results[5], credit_facility_balance=results[5].credit_facility_balance + 1)]
    violation, = run_invariant(CHARGE, drawn, ctx)
    assert violation.year == 2031 and "the home's value that year" in violation.message
