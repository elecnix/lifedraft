"""Next year's GIS depends on this year's income, and the taxable part of an emergency sale is income too (#816)."""
import pytest

from countries.canada.retirement import gis_benefit
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_691_emergency_sale_tax import MODES, OAS, OAS_THRESHOLD, retired


def two_years(mode, *, planned=0, expense=0, investments=(0, 0), **accounts):
    """A single retiree who lives on the OAS. ``planned`` is spent every year, ``expense`` in the first one."""
    member = {**retired('primary', 0, **accounts), 'cpp_monthly_estimated': 0}
    return FamilySimulation(SimulationConfig(
        projection_years=2, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        mortgage_balance=0, mortgage_rate=0.05, amortization_years=25, margin_available=0, children=[], time_step=mode,
        family_members=[member], savings_rate=0.0, house_value=0, non_reg_yield_rate=0.0,
        portfolio_data={'accounts': {'non_reg': {'balance': investments[0], 'cost_basis': investments[1]}}},
        cash_flows=[{'year': 2026, 'amount': -expense}] if expense else [],
        retirement_data={'spending_target': OAS + planned, 'oas_annual_max': OAS,
                         'oas_clawback_threshold': OAS_THRESHOLD, 'drawdown_order': ['rrsp']})).run()


@MODES
@pytest.mark.parametrize('cash', [5_000, 20_000])
def test_an_emergency_rrsp_sale_lowers_next_years_gis_like_a_planned_withdrawal(mode, cash):
    kept = two_years(mode, rrsp_balance=300_000)[1].gis_income
    planned = two_years(mode, planned=cash, rrsp_balance=300_000)
    emergency = two_years(mode, expense=cash, rrsp_balance=300_000)
    sold = sum(event['gross_drawn'] for event in emergency[0].forced_liquidation_events)
    assert sold >= cash and planned[0].drawdown_income == pytest.approx(sold, abs=0.01)
    assert emergency[1].gis_income == pytest.approx(planned[1].gis_income, abs=0.01)
    assert emergency[1].gis_income == pytest.approx(gis_benefit(sold, is_coupled=False, year=2027)['gis_amount'], abs=0.01)
    assert emergency[1].gis_income < kept


@MODES
def test_a_tfsa_sold_in_an_emergency_leaves_the_gis_alone(mode):
    kept = two_years(mode, tfsa_balance=50_000)[1].gis_income
    year, following = two_years(mode, expense=20_000, tfsa_balance=50_000)
    assert year.forced_liquidation_events
    assert following.gis_income == kept > 0


@MODES
def test_only_the_taxable_half_of_a_gain_counts(mode):
    """Half of each dollar sold is gain, and half of the gain is taxable, at 25.69%.
    20,000 / (1 - 0.25 x 0.2569) = 21,372.66 sold, so 5,343.16 is taxable. GIS counts what exceeds 4,000,
    and takes back half of it: 1,616.00 - 1,343.16 / 2 = 944.42."""
    year, following = two_years(mode, expense=20_000, investments=(40_000, 20_000))
    (sale,) = year.forced_liquidation_events
    assert sale['gross_drawn'] == pytest.approx(21_372.66, abs=0.01)
    assert following.gis_income == pytest.approx(944.42, abs=0.01)
