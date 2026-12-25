"""Issue #846: a loss of an earlier year lowers taxable income, not net income, so it
protects no OAS. Every amount is invented."""
import pytest

from countries.canada.retirement_transition import plan_drawdown_net
from countries.canada.withdrawal_tax import BracketTax, Income
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import default_tax_provider

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
OAS, OAS_THRESHOLD = 8_908.0, 95_323.0
PRICE = BracketTax(2026, default_tax_provider().get_combined_brackets(2026, 'quebec'), OAS_THRESHOLD)


def retired(role, pension):
    """67 years old, with 6,000 of QPP, 8,908 of OAS and this pension."""
    return {'role': role, 'id': role, 'gross_income': 0, 'birth_year': 1959, 'retirement_age': 65,
            'cpp_monthly_estimated': 500, 'pension_income_annual': pension, 'rrsp_room_accumulated': 0,
            'tfsa_room_accumulated': 0}


def first_year(mode, past_losses, spend_more):
    """The issue's couple: 90,000 and 16,000 of pension and QPP, and investments that cost nothing."""
    income = 90_000 + 16_000 + 2 * OAS
    simulation = FamilySimulation(SimulationConfig(
        projection_years=1, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, house_value=0, mortgage_balance=0, margin_available=0, savings_rate=0.0,
        children=[], time_step=mode, family_members=[retired('primary', 84_000), retired('spouse', 10_000)],
        portfolio_data={'accounts': {'non_reg': {'balance': 400_000, 'cost_basis': 0}}},
        retirement_data={'spending_target': income + spend_more, 'oas_annual_max': OAS,
                         'oas_clawback_threshold': OAS_THRESHOLD, 'drawdown_order': ['tfsa', 'non_reg', 'rrsp']}))
    simulation._state.jurisdiction_state['canada']['capital_loss_carryforward'] = {'primary': past_losses}
    return simulation.run()[0]


@MODES
def test_a_past_loss_protects_no_oas(mode):
    year = first_year(mode, past_losses=200_000, spend_more=60_000)
    assert 400_000 - year.non_reg_balance == pytest.approx(65_446.22, abs=0.01)
    # 15% of (90,000 + 8,908 of OAS + the taxable half of the gain - 95,323).
    gain = 65_446.22 / 2
    assert 2 * OAS - year.oas_income == pytest.approx(0.15 * (90_000 + OAS + gain - OAS_THRESHOLD), abs=0.01)
    assert year.capital_loss_offset_priced == pytest.approx(gain, abs=0.01)


def sale(incomes, loss, need=60_000.0, pot=400_000.0, **more):
    return plan_drawdown_net(need, ['non_reg'], {}, pot, 0.0, PRICE, incomes, cg_loss_offset={'primary': loss}, **more)


def test_the_loss_lowers_the_tax_and_leaves_the_oas_as_it_was():
    """The same 60,000 sold, by someone whose OAS the gain takes back, with and without the loss."""
    incomes = {'primary': Income(qpp_cpp=90_000, oas=OAS)}
    without, with_loss = (sale(incomes, loss, need=400_000.0, pot=60_000.0) for loss in (0.0, 30_000.0))
    assert without.total_withdrawn == with_loss.total_withdrawn == 60_000
    assert with_loss.oas_clawback == without.oas_clawback == pytest.approx(537.75 + 4_500, abs=0.01)
    assert sum(without.tax_by_balance.values()) > 10_000
    assert sum(with_loss.tax_by_balance.values()) == 0


def test_the_income_that_a_later_sale_starts_from_holds_the_gain_and_the_loss():
    plan = sale({'primary': Income(qpp_cpp=90_000, oas=OAS)}, 10_000.0)
    gain = plan.total_withdrawn / 2
    assert plan.income_added == {'primary': Income(taxable_gains=pytest.approx(gain),
                                                   losses_carried_forward=pytest.approx(10_000))}
    assert plan.taxable_withdrawn == plan.taxable_by_owner['primary'] == pytest.approx(gain - 10_000)


def test_no_loss_is_used_where_no_income_is_left_to_tax():
    """Interest of 50,000 already covers the gain of 30,000."""
    plan = sale({'primary': Income(interest_paid=50_000)}, 40_000.0)
    assert (plan.total_withdrawn, plan.cg_loss_offset_used) == (60_000, {})


def test_without_oas_nothing_changes():
    """Covering 30,000 of gain costs nothing, so the sale is what is needed."""
    plan = sale({'primary': Income(qpp_cpp=90_000)}, 30_000.0)
    assert (plan.total_withdrawn, plan.cg_loss_offset_used) == (60_000, {'primary': 30_000})
