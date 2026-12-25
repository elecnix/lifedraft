"""Issue #823: the gain on a sold property counts in the minimum tax.

One Quebec adult is paid 100,000 and sells a property in 2026 for 700,000 more than
nothing owed. Quebec's expected amount is worked out from its 2026 brackets:
19% x (income + untaxed half - 183,680) less half of the basic credit, against the
regular tax on the income less the whole basic credit.
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
BASIC_CREDIT = 18_952 * 0.14


def quebec_extra_tax(income, untaxed_gain):
    regular = (54_345 * 0.14 + 54_335 * 0.19 + 23_565 * 0.24
               + (income - 132_245) * 0.2575 - BASIC_CREDIT)
    minimum = 0.19 * (income + untaxed_gain - 183_680) - BASIC_CREDIT / 2
    return max(0.0, minimum - regular)


def _sale(gain, periods=(), owners=None):
    return {'value_share': gain + 100_000.0, 'acb_share': 100_000.0,
            'sale': {'year': 2026, 'selling_costs': 0.0,
                     'owner_roles': owners or {'primary': 1.0},
                     'designated_principal_residence_years': list(periods)}}


def _run(time_step, *, rental=None, home=None, savings=0.0, cost=0.0, years=1, **config):
    if rental:
        config['properties'] = [{'id': 'rental', 'kind': 'rental', 'secured_share': 0.0,
                                 'net_equity': rental['value_share'], **rental}]
    if home:
        config['principal_sale'] = {
            'value_share': home['value_share'], 'acb_share': home['acb_share'], **home['sale']}
    config.setdefault('family_members', [
        {'role': 'primary', 'id': 'primary', 'gross_income': 100_000, 'birth_year': 1980,
         'retirement_age': 65, 'cpp_monthly_estimated': 0}])
    config.setdefault('province', 'quebec')
    cfg = SimulationConfig(
        projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0,
        salary_growth=0.0, non_reg_yield_rate=0.0, children=[],
        house_value=home['value_share'] if home else 0.0, mortgage_balance=0.0,
        margin_available=0, savings_rate=0.0, time_step=time_step,
        portfolio_data={'accounts': {'non_reg': {'balance': savings, 'cost_basis': cost}}},
        **config)
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


@TIME_STEPS
def test_a_sold_rental_owes_the_minimum_tax(time_step):
    year = _run(time_step, rental=_sale(600_000.0))[0]
    assert year.realized_capital_gains == 600_000.0
    assert quebec_extra_tax(400_000, 300_000) == pytest.approx(6_892.98, abs=0.01)
    assert year.qc_imr_surcharge == pytest.approx(6_892.98, abs=0.01)
    assert year.amt_surcharge > 0


@TIME_STEPS
def test_the_exempt_part_of_a_home_stays_out(time_step):
    """Exempt for 2 of the 10 years from 2017 to 2026. The law adds one year, so 3 in 10
    of the gain is exempt."""
    periods = [{'from': '2017-01-01', 'to': '2017-12-31'},
               {'from': '2026-01-01', 'to': None}]
    year = _run(time_step, home=_sale(1_000_000.0, periods))[0]
    assert year.principal_sale_realized_gain == 1_000_000.0
    assert year.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(100_000 + 350_000, 350_000), abs=0.01)
    assert year.qc_imr_surcharge > 0


@TIME_STEPS
def test_an_exempt_home_owes_nothing(time_step):
    year = _run(time_step, home=_sale(1_000_000.0, [{'from': '2010-01-01', 'to': None}]))[0]
    assert (year.amt_surcharge, year.qc_imr_surcharge) == (0.0, 0.0)


@TIME_STEPS
def test_the_year_after_the_sale_owes_nothing(time_step):
    after = _run(time_step, rental=_sale(600_000.0), years=2)[1]
    assert (after.amt_surcharge, after.qc_imr_surcharge) == (0.0, 0.0)
