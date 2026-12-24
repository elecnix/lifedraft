"""Issue #556: a forced sale's taxable income counts in the minimum tax.

When cash runs short, the engine sells investments and withdraws from the RRSP.
That income was missing from both the minimum tax and the regular tax it is
compared with, apart from the untaxed half of the gain, so the charge was wrong.

The expected amounts were worked out by hand for 2026, from the brackets, the
20.5% federal and 19% Quebec minimum rates, and the exemptions of 181,440 and
183,680. Each one compares the minimum with regular tax on the whole income.
"""

import pytest

from countries.canada.amt import AMTCredit
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig


def one_year(*, savings, cost, rrsp, living_costs, credit=0.0):
    """A Quebec worker paid 100,000 whose living costs force a sale in 2026."""
    config = SimulationConfig.from_dict({
        'family': {'members': [{
            'role': 'primary', 'birth_year': 1980, 'gross_income': 100_000,
            'retirement_age': 65, 'cpp_monthly_estimated': 0,
            'rrsp_balance': rrsp}]},
        'assumptions': {
            'start_year': 2026, 'projection_years': 1, 'investment_return': 0.0,
            'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True},
        'portfolio': {'accounts': {
            'non_reg': {'balance': savings, 'cost_basis': cost}}},
        'savings': {'rate': 0.0}, 'tax': {'province': 'qc'}})
    config.living_costs = living_costs
    config.non_reg_yield_rate = 0.0
    simulation = FamilySimulation(config, adapter=CanadaAdapter(config))
    if credit:
        simulation._state.jurisdiction_state['canada']['amt_credit_buckets'] = [
            AMTCredit(year=2025, amount=credit)]
    return simulation.run()[0]


def sold(year, source):
    return next(e for e in year.forced_liquidation_events if e['source'] == source)


def test_half_of_the_gain_counts_as_income():
    year = one_year(savings=2_000_000, cost=100_000, rrsp=0, living_costs=900_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(949_174.91, abs=0.01)
    assert year.amt_surcharge == pytest.approx(42_431.18, abs=0.01)
    assert year.qc_imr_surcharge == pytest.approx(26_953.30, abs=0.01)


def test_an_rrsp_withdrawal_counts_once():
    """Left out, the federal minimum tax would be 15,596.65; counted twice, 1,486.65."""
    year = one_year(savings=600_000, cost=50_000, rrsp=100_000, living_costs=900_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(550_000, abs=0.01)
    assert sold(year, 'registered')['gross_drawn'] == pytest.approx(100_000, abs=0.01)
    assert year.amt_surcharge == pytest.approx(8_541.65, abs=0.01)
    assert year.qc_imr_surcharge == 0


def test_a_loss_does_not_lower_the_income():
    """A past credit comes back up to regular tax on the pay alone, 11,427.74."""
    year = one_year(savings=300_000, cost=500_000, rrsp=0, living_costs=250_000,
                    credit=50_000)
    assert sold(year, 'non_reg')['realized_gain'] < -100_000
    assert year.amt_credit_recovered == pytest.approx(11_427.74, abs=0.01)


def test_a_large_rrsp_withdrawal_leaves_no_minimum_tax():
    """Regular tax on the gain and the withdrawal is already above the minimum."""
    year = one_year(savings=600_000, cost=50_000, rrsp=800_000, living_costs=900_000)
    assert sold(year, 'non_reg')['realized_gain'] == pytest.approx(550_000, abs=0.01)
    assert sold(year, 'registered')['gross_drawn'] == pytest.approx(511_960.70, abs=0.01)
    assert (year.amt_surcharge, year.qc_imr_surcharge, year.amt_unfunded) == (0, 0, 0)
