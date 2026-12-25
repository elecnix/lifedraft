"""Issue #641: the CRA's form T691 compares the minimum with the federal tax before
the Quebec abatement. A Quebec resident then gets the 16.5% abatement on the minimum
tax as well, so the extra tax, and what comes back later, is 83.5% of the difference."""

import pytest

import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
from canada_state_accessors import _default_canada_state
from countries.canada.amt import AMTCredit
from rule_registry import RULES, YearWorkingState
from simulation_config import SimulationConfig
from simulation_state import SimState, _build_year_inputs, simulate_year_pure
from test_issue_710_wire_amt import _amt_ctx


def _config(province):
    return SimulationConfig(
        projection_years=8, investment_return=0.0, mortgage_balance=0,
        mortgage_rate=0.05, margin_available=0, province=province, start_year=2025,
        family_members=[{'role': 'primary', 'gross_income': 0, 'birth_year': 1975}],
        children=[])


def _assess(province, pay, gain=0.0, credit=0.0):
    """The rule on one 2025 return. ``credit`` is a minimum tax paid in 2024."""
    ws = YearWorkingState(year=0)
    ws.drawdown_realized_capital_gain = gain
    ws.drawdown_taxable_primary = 0.5 * gain
    ws.new_nonreg_bal = ws.new_nonreg_acb = 1_000_000.0
    RULES['amt'](ws, _amt_ctx(
        config=_config(province), calendar_year=2025, primary_income_pre=pay,
        primary_retired=False,
        amt_credit_opening={'primary': (AMTCredit(2024, credit),) * bool(credit)}))
    return ws


def _cycle(province, pay=90_000.0):
    """2025: a retired person sells 1,000,000 of investments, all gain. Then seven
    years of work, each through the engine."""
    config = _config(province)
    state = SimState(non_reg_balance=1_000_000.0, non_reg_acb=0.0,
                     jurisdiction_state={'canada': _default_canada_state()})
    years = []
    for year in range(8):
        selling = year == 0
        result, state = simulate_year_pure(state=state, year=year, inputs=_build_year_inputs(
            allocations={'_primary_income': 0 if selling else pay,
                         '_annual_savings': 0},
            config=config, investment_return=0.0, calendar_year=2025 + year,
            primary_marginal_rate=0.5, retiree_marginal_rate=0.5,
            primary_income_pre=0.0 if selling else pay,
            primary_taxable_income=0.0 if selling else pay,
            any_retired=selling,
            drawdown_net_target=450_000.0 if selling else 0.0,
            drawdown_order=['non_reg'],
            retirement_spending_target=450_000.0 if selling else 0.0))
        years.append(result)
    return years


@pytest.mark.parametrize('province, extra', [('quebec', 5_362.05), ('ontario', 6_421.61)])
def test_one_person_matches_the_2025_form(province, extra):
    """60,000 of pay and a gain of 600,000, worked through T691 by hand:

    - minimum: 20.5% x (660,000 - 177,882) - half of 2,321.31 of credits = 97,673.53
    - basic federal tax: 93,573.23 - 2,321.31 = 91,251.92
    - difference: 6,421.61, of which a Quebec resident pays 83.5%

    A year of 250,000 of pay gives it all back."""
    paid = _assess(province, pay=60_000.0, gain=600_000.0).amt_surcharge
    assert paid == pytest.approx(extra, abs=0.01)
    back = _assess(province, pay=250_000.0, credit=paid)
    assert back.amt_credit_recovered == pytest.approx(extra, abs=0.01)
    assert back.amt_credit_closing['primary'] == ()


@pytest.mark.parametrize('province', ['quebec', 'ontario'])
def test_what_comes_back_never_exceeds_what_was_paid(province):
    years = _cycle(province)
    paid = years[0].amt_surcharge
    assert paid > 5_000 and years[0].amt_unfunded == 0
    assert all(y.amt_surcharge == 0 for y in years[1:])
    left = paid
    for y in years[1:]:
        left -= y.amt_credit_recovered
        assert left >= -0.01
        assert y.amt_credit_balance == pytest.approx(left, abs=0.01)
    assert sum(y.amt_credit_recovered for y in years) > 0


def test_a_quebec_resident_pays_and_gets_back_the_same_share():
    """The federal tax is the same in both provinces, except for the abatement."""
    quebec, ontario = _cycle('quebec'), _cycle('ontario')
    for q, o in zip(quebec, ontario):
        assert q.amt_surcharge == pytest.approx(0.835 * o.amt_surcharge, abs=0.01)
        assert q.amt_credit_recovered == pytest.approx(
            0.835 * o.amt_credit_recovered, abs=0.01)
