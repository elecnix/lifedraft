"""Issue #609: a minimum tax the household did not pay is never refunded.

A capital gain in 2026 makes the AMT and Quebec's IMR bite; the credit those
payments carry comes back in 2027, a year of ordinary pay. The first test
runs both years through ``simulate_year_pure``; the others call the ``amt``
rule to set the pot exactly. Fabricated round figures.
"""

import pytest

import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
from canada_state_accessors import _default_canada_state
from countries.canada.amt import AMTCredit
from rule_registry import RULES, YearWorkingState
from simulation_config import SimulationConfig
from simulation_state import SimState, _build_year_inputs, simulate_year_pure
from test_issue_710_wire_amt import _amt_ctx, _retired_config

GAIN = 600_000.0


def _gain_year(pot):
    """2026: 60,000 of pay, a 600,000 gain, and ``pot`` in the non-reg
    account to pay the minimum tax from."""
    ws = YearWorkingState(year=0)
    ws.drawdown_realized_capital_gain = GAIN
    ws.drawdown_taxable_primary = 0.5 * GAIN
    ws.new_nonreg_bal = ws.new_nonreg_acb = pot
    RULES['amt'](ws, _amt_ctx(primary_income_pre=60_000.0,
                              primary_retired=False))
    return ws


def _recovery_year(gain_year):
    """2027: 250,000 of pay, no gain, the 2026 credits carried in."""
    ws = YearWorkingState(year=1)
    ws.new_nonreg_bal = ws.new_nonreg_acb = 0.0
    RULES['amt'](ws, _amt_ctx(
        year=1, calendar_year=2027, primary_income_pre=250_000.0,
        primary_retired=False,
        amt_credit_opening=gain_year.amt_credit_closing,
        qc_imr_credit_opening=gain_year.qc_imr_credit_closing))
    return ws


def _credits(ws):
    return (sum(c.amount for held in ws.amt_credit_closing.values() for c in held),
            sum(c.amount for held in ws.qc_imr_credit_closing.values() for c in held))


def test_an_unpaid_minimum_tax_never_adds_money():
    year_0 = _gain_year(pot=0.0)
    assert year_0.amt_unfunded > 10_000.0, "the scenario leaves tax unpaid"
    # Federal: 83.5% x (96,961.70 of minimum - 90,489.85 of basic federal tax)
    assert year_0.amt_surcharge == pytest.approx(5_403.99, abs=0.01)
    # Quebec: 19% x (660,000 - 183,680) - 82,234.46 of regular tax, + 50% of the
    # basic credit of 2,653.28 (#812)
    assert year_0.qc_imr_surcharge == pytest.approx(9_592.98, abs=0.01)
    assert year_0.amt_unfunded == pytest.approx(14_996.97, abs=0.01)
    assert _credits(year_0) == (0.0, 0.0)
    assert _recovery_year(year_0).new_nonreg_bal == 0.0


def test_no_money_appears_across_two_engine_years():
    """The whole non-reg account, all gain, is drawn and spent in 2026, so the
    minimum tax on it finds an empty pot. 2027 is a year of pay."""
    state = SimState(non_reg_balance=1_000_000.0, non_reg_acb=0.0,
                     jurisdiction_state={'canada': _default_canada_state()})
    first, state = simulate_year_pure(state=state, year=0, inputs=_build_year_inputs(
        allocations={'_primary_income': 0, '_annual_savings': 0},
        config=_retired_config(), investment_return=0.0, calendar_year=2026,
        primary_marginal_rate=0.53, retiree_marginal_rate=0.53,
        drawdown_net_target=2_000_000.0, drawdown_order=['non_reg'],
        any_retired=True, retirement_spending_target=2_000_000.0))
    assert first.amt_unfunded > 0.0, "the scenario leaves tax unpaid"
    assert state.jurisdiction_state['canada']['amt_credit_buckets'] == {'primary': (), 'spouse': ()}
    assert state.jurisdiction_state['canada']['qc_imr_credit_buckets'] == {'primary': (), 'spouse': ()}
    assert _pay_year(state).non_reg_balance == 0.0

    # The control: that year of pay does turn a carried credit into money.
    state.jurisdiction_state['canada']['amt_credit_buckets'] = {
        'primary': (AMTCredit(year=2026, amount=5_000.0),)}
    assert _pay_year(state).non_reg_balance == pytest.approx(5_000.0)


def _pay_year(state):
    """2027 through the engine: 250,000 of pay and nothing saved."""
    working = SimulationConfig(
        projection_years=2, investment_return=0.0, mortgage_balance=0,
        mortgage_rate=0.05, margin_available=0, province='quebec',
        family_members=[{'role': 'primary', 'gross_income': 250_000.0,
                         'birth_year': 1980}],
        children=[])
    _, closing = simulate_year_pure(state=state, year=1, inputs=_build_year_inputs(
        allocations={'_primary_income': 250_000.0, '_annual_savings': 0},
        config=working, investment_return=0.0, calendar_year=2027,
        primary_marginal_rate=0.53, primary_income_pre=250_000.0,
        primary_taxable_income=250_000.0))
    return closing


def test_credit_recovered_this_year_counts_as_payment(monkeypatch):
    """The gain's federal surcharge is partly met by an older Quebec credit
    recovered the same year, with nothing in the pot. Quebec's minimum is set
    to zero so that only the federal tax adds a charge."""
    monkeypatch.setattr(
        "countries.canada.amt.compute_quebec_imr",
        lambda **_: {'imr_surcharge': 0.0, 'imr_minimum': 0.0})
    ws = YearWorkingState(year=0)
    ws.drawdown_realized_capital_gain = GAIN
    ws.drawdown_taxable_primary = 0.5 * GAIN
    RULES['amt'](ws, _amt_ctx(
        primary_income_pre=60_000.0, primary_retired=False,
        qc_imr_credit_opening={'primary': (AMTCredit(year=2025, amount=4_000.0),)}))
    assert ws.qc_imr_credit_recovered == pytest.approx(4_000.0)
    assert ws.amt_unfunded > 0.0
    assert _credits(ws)[0] == pytest.approx(4_000.0)


def test_a_charge_paid_in_part_carries_only_the_part_paid():
    """Each tax's credit is its surcharge times the share of the combined
    charge that was paid."""
    year_0 = _gain_year(pot=10_000.0)
    charge = year_0.amt_surcharge + year_0.qc_imr_surcharge
    assert year_0.amt_unfunded == pytest.approx(charge - 10_000.0)
    assert _credits(year_0) == pytest.approx((
        year_0.amt_surcharge * 10_000.0 / charge,
        year_0.qc_imr_surcharge * 10_000.0 / charge))
    assert _recovery_year(year_0).new_nonreg_bal == pytest.approx(10_000.0)


def test_a_charge_paid_in_full_is_carried_in_full():
    year_0 = _gain_year(pot=100_000.0)
    assert year_0.amt_unfunded == 0.0
    assert _credits(year_0) == pytest.approx(
        (year_0.amt_surcharge, year_0.qc_imr_surcharge))
