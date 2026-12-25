"""Issue #556: a forced sale's taxable income counts in the minimum tax.

When cash runs short, the engine sells investments and empties registered accounts.
That income was missing from both the minimum tax and the regular tax it is
compared with, apart from the untaxed half of the gain, so the charge was wrong.

The expected amounts were worked out by hand for 2026, from the brackets, the
20.5% federal and 19% Quebec minimum rates, and the exemptions of 181,440 and
183,680. Each one compares the minimum with regular tax on the whole income.
The living costs are more than the savings can pay, so everything is sold and the
amounts don't depend on what a sale costs.
"""

import pytest

from countries.canada.amt import AMTCredit
from countries.canada.adapter import CanadaAdapter
from rule_registry import RULES
from rules_solvency import sell_for_cash
from simulation import FamilySimulation
from simulation_config import SimulationConfig


MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])


def one_year(mode, *, savings, cost, living_costs, credit=0.0, lira=None, **person):
    """A Quebec worker paid 100,000 whose living costs force a sale in 2026."""
    config = SimulationConfig.from_dict({
        'family': {'members': [{
            'role': 'primary', 'birth_year': 1980, 'gross_income': 100_000,
            'retirement_age': 65, 'cpp_monthly_estimated': 0,
            'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **person}]},
        'assumptions': {
            'start_year': 2026, 'projection_years': 1, 'investment_return': 0.0,
            'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True},
        'portfolio': {'accounts': {
            'non_reg': {'balance': savings, 'cost_basis': cost}}},
        'savings': {'rate': 0.0}, 'tax': {'province': 'qc'}})
    config.living_costs = living_costs
    config.time_step = mode
    config.lira_data = lira or {}
    config.non_reg_yield_rate = 0.0
    simulation = FamilySimulation(config, adapter=CanadaAdapter(config))
    if credit:
        simulation._state.jurisdiction_state['canada']['amt_credit_buckets'] = {
            'primary': (AMTCredit(year=2025, amount=credit),)}
    return simulation.run()[0]


def sold(year, source):
    return next(e for e in year.forced_liquidation_events if e['source'] == source)


@MODES
def test_half_of_the_gain_counts_as_income(mode):
    year = one_year(mode, savings=1_049_174.91, cost=100_000, living_costs=2_000_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(949_174.91, abs=0.01)
    assert year.amt_surcharge == pytest.approx(42_431.18, abs=0.01)
    assert year.qc_imr_surcharge == pytest.approx(26_953.30, abs=0.01)


@MODES
def test_two_sales_owe_the_minimum_tax_of_one(mode, monkeypatch):
    """The first sale pays the living costs, and a second one in the same year empties the account."""
    check, second = RULES['solvency'], []

    def both(ws, ctx):
        fired = check(ws, ctx)
        second.extend(sell_for_cash(ws, ctx, 2_000_000)[1])
        return fired
    monkeypatch.setitem(RULES, 'solvency', both)
    year = one_year(mode, savings=1_000_000, cost=0, living_costs=450_000)
    first = year.forced_liquidation_events[0]
    assert first['gross_drawn'] > 100_000 and second[0]['gross_drawn'] > 100_000
    assert year.forced_liquidation_events == [first, *second]
    assert year.realized_capital_gains == pytest.approx(1_000_000, abs=0.01)
    assert year.forced_liquidation_tax == pytest.approx(first['tax'] + second[0]['tax'])
    assert year.amt_surcharge == pytest.approx(45_847.90, abs=0.01)
    assert year.qc_imr_surcharge == pytest.approx(30_066.34, abs=0.01)


@MODES
def test_an_rrsp_withdrawal_counts_once(mode):
    """Left out, the federal minimum tax would be 15,596.65; counted twice, 1,486.65."""
    year = one_year(mode, savings=600_000, cost=50_000, rrsp_balance=100_000, living_costs=900_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(550_000, abs=0.01)
    assert sold(year, 'registered')['gross_drawn'] == pytest.approx(100_000, abs=0.01)
    assert year.amt_surcharge == pytest.approx(8_541.65, abs=0.01)
    assert year.qc_imr_surcharge == 0


@MODES
def test_a_loss_does_not_lower_the_income(mode):
    """A past credit comes back up to regular tax on the pay alone, 11,427.74."""
    year = one_year(mode, savings=300_000, cost=500_000, living_costs=250_000,
                    credit=50_000)
    assert sold(year, 'non_reg')['realized_gain'] < -100_000
    assert year.amt_credit_recovered == pytest.approx(11_427.74, abs=0.01)


@MODES
def test_a_large_rrsp_withdrawal_leaves_no_minimum_tax(mode):
    """Regular tax on the gain and the withdrawal is already above the minimum."""
    year = one_year(mode, savings=600_000, cost=50_000, rrsp_balance=511_960.70, living_costs=2_000_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(550_000, abs=0.01)
    assert sold(year, 'registered')['gross_drawn'] == pytest.approx(511_960.70, abs=0.01)
    assert (year.amt_surcharge, year.qc_imr_surcharge, year.amt_unfunded) == (0, 0, 0)


@MODES
@pytest.mark.parametrize('account', ['fhsa', 'lif'])
def test_an_fhsa_or_a_lif_counts_like_an_rrsp(mode, account):
    """100,000 taken from either costs the same minimum tax as from the RRSP."""
    saved = ({'fhsa_balance': 100_000, 'fhsa_room_accumulated': 0} if account == 'fhsa' else
             {'birth_year': 1959, 'retirement_age': 75, 'lira': {
                 'balance': 100_000, 'birth_year': 1959, 'conversion_year': 2025,
                 'jurisdiction': 'quebec', 'reference_rate': 0.06, 'owner': 'primary'}})
    year = one_year(mode, savings=600_000, cost=50_000, living_costs=900_000, **saved)
    drawn = sold(year, account)['gross_drawn'] + year.lif_withdrawal
    assert drawn == pytest.approx(100_000, abs=0.01)
    assert year.cpp_income == year.oas_income == 0
    assert year.amt_surcharge == pytest.approx(8_541.65, abs=0.01)
    assert year.qc_imr_surcharge == 0
