"""Issue #845: a loss held from last year and then denied never enters this year's result."""
import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

MODES = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _years(time_step):
    """Bills of 400,000 force sales at a loss each year. The exempt home sold in 2028 has no
    taxable gain, and its price buys investments back."""
    cfg = SimulationConfig(
        projection_years=3, start_year=2026, investment_return=0.0, inflation=0.0,
        salary_growth=0.0, non_reg_yield_rate=0.0, province='quebec', children=[],
        house_value=1_100_000.0, mortgage_balance=0.0, margin_available=0, savings_rate=0.0,
        time_step=time_step, living_costs=400_000.0,
        family_members=[{'role': 'primary', 'id': 'primary', 'gross_income': 100_000,
                         'birth_year': 1980, 'retirement_age': 65, 'cpp_monthly_estimated': 0}],
        portfolio_data={'accounts': {
            'non_reg': {'balance': 1_500_000.0, 'cost_basis': 3_000_000.0}}},
        principal_sale={
            'value_share': 1_100_000.0, 'acb_share': 100_000.0, 'year': 2028,
            'selling_costs': 0.0, 'owner_roles': {'primary': 1.0},
            'designated_principal_residence_years': [{'from': '2000-01-01', 'to': None}]})
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


@MODES
def test_a_denied_held_loss_leaves_past_losses_alone(time_step):
    _, before, sold = _years(time_step)
    assert before.capital_loss_carryforward == pytest.approx(163_855.25, abs=0.01)
    assert sold.superficial_loss_denied > before.superficial_loss_pended > 0
    assert sold.capital_loss_offset_priced == sold.capital_loss_added == 0
    assert sold.capital_loss_carryforward == pytest.approx(163_855.25, abs=0.01)


@MODES
def test_the_denied_loss_still_raises_the_cost(time_step):
    sold = _years(time_step)[-1]
    assert sold.superficial_loss_acb_added == sold.superficial_loss_denied
