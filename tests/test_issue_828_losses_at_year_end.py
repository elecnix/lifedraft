"""Issue #828: at the end of the year, losses give back the tax they should have lowered.

A property's tax, a loan prepayment's and a sale made before the loss are all charged on the
whole gain. The end of the year compares the tax charged with the tax that the losses leave,
and gives the difference back. Every amount is invented."""
from unittest.mock import patch

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.withdrawal_tax import BracketTax, Income
from rule_registry import RULES
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import default_tax_provider
from trajectory_invariants import run_invariant

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
OAS, OAS_THRESHOLD = 8_908.0, 95_323.0
TAX = BracketTax(2026, default_tax_provider().get_combined_brackets(2026, 'quebec'), OAS_THRESHOLD)


def income_tax(income):
    return TAX({'primary': income})['primary'].income_tax


def adult(role, pay=0, pension=0, **accounts):
    """45 years old and working, or 67 and retired when there is a pension."""
    return {'role': role, 'id': role, 'gross_income': pay, 'birth_year': 1959 if pension else 1981,
            'retirement_age': 65, 'cpp_monthly_estimated': 0, 'pension_income_annual': pension,
            'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **accounts}


def rental(gain, owner='primary', year=2026):
    """A rental without a loan, sold for ``gain`` more than it cost."""
    return [{'id': 'rental', 'kind': 'rental', 'secured_share': 0.0, 'net_equity': gain + 100_000.0,
             'value_share': gain + 100_000.0, 'acb_share': 100_000.0,
             'sale': {'year': year, 'selling_costs': 0.0, 'owner_roles': {owner: 1.0},
                      'designated_principal_residence_years': []}}]


def run(mode, *, members=None, investments=(0.0, 0.0), past=None, held=(), bills=(), spending=0.0,
        years=1, living_costs=1.0, **config):
    """A Quebec couple. ``investments`` is their value and their cost. ``bills`` are paid once,
    one a year. ``past`` is the taxable part of older losses, by adult."""
    built = SimulationConfig(**{**dict(
        projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, province='quebec', house_value=0, mortgage_balance=0, margin_available=0,
        savings_rate=0.0, children=[], time_step=mode, living_costs=living_costs,
        family_members=members or [adult('primary', 100_000), adult('spouse', 100_000)],
        portfolio_data={'accounts': {'non_reg': {'balance': investments[0], 'cost_basis': investments[1]}}},
        cash_flows=[{'year': 2026 + i, 'amount': -bill} for i, bill in enumerate(bills) if bill],
        retirement_data={'spending_target': spending, 'oas_annual_max': OAS,
                         'oas_clawback_threshold': OAS_THRESHOLD,
                         'drawdown_order': ['tfsa', 'non_reg', 'rrsp']}), **config})
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built))
    canada = simulation._state.jurisdiction_state['canada']
    canada['capital_loss_carryforward'] = dict(past or {})
    canada['superficial_loss_pending'] = [{'year': 2025, **entry} for entry in held]
    return simulation.run()


# ---- the emergency sale ----

@MODES
def test_the_emergency_sale_uses_past_losses_so_the_rrsp_stays(mode):
    """No income, and 100,000 to pay. The investments are worth 100,000 and cost nothing. The
    past losses cover the whole gain."""
    nobody = [adult('primary', rrsp_balance=100_000), adult('spouse')]
    year = run(mode, members=nobody, investments=(100_000.0, 0.0), living_costs=100_000.0,
               past={'primary': 50_000.0})[0]
    assert year.total_rrsp == 100_000
    assert (year.ruined, year.forced_liquidation_tax) == (False, 0)
    assert year.capital_loss_carryforward == pytest.approx(0, abs=0.01)


@MODES
def test_the_emergency_sale_uses_past_losses_so_the_bills_are_paid(mode):
    year = run(mode, members=[adult('primary'), adult('spouse')], investments=(100_000.0, 0.0),
               living_costs=100_000.0, past={'primary': 50_000.0})[0]
    assert year.solvency_shortfall - year.solvency_covered == pytest.approx(0, abs=0.01)
    assert not year.ruined
