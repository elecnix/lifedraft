"""Issue #697: the yearly cash check counts the GIS that the household receives.

The Guaranteed Income Supplement already made the retirement withdrawal smaller. The
check then left it out of the income, and looked for the same money a second time.
"""
import pytest

from simulation import FamilySimulation, SimulationConfig
from trajectory_invariants import check_cash_flow_solvency_identity

START = 2026


def _run(mode, target, savings=3_000, years=6, **person):
    """One retired adult with a budget, no debt, and an RRSP only when declared."""
    config = {
        "family": {"members": [{
            "role": "primary", "gross_income": 0, "birth_year": 1954,
            "retirement_age": 65, "cpp_monthly_estimated": 0,
            "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0, **person}],
            "children": []},
        "property": {"house_value": 0, "mortgage_balance": 0, "mortgage_rate": 0.05,
                     "margin_available": 0, "heloc_rate": 0.06},
        "accounts": {"resp_current_balance": 0},
        "portfolio": {"accounts": {
            "non_reg": {"balance": savings, "cost_basis": savings}}},
        "savings": {"rate": 0.0},
        "household_budget": {"living_costs": 20_000},
        "assumptions": {"start_year": START, "projection_years": years, "inflation": 0.0,
                        "time_step": mode},
        "return_model": {"type": "fixed", "rate": 0.04},
        "retirement": {"spending_target": target},
    }
    return FamilySimulation(SimulationConfig.from_dict(config), use_readvanceable=False).run()


MODES = pytest.mark.parametrize("mode", ["yearly", "monthly"])


def _income(year):
    return (year.after_tax_income + year.cpp_income + year.oas_income
            + year.pension_income + year.gis_income)


@MODES
def test_a_household_whose_benefits_cover_its_target_is_not_out_of_money(mode):
    for year in _run(mode, target=10_500)[1:]:
        assert year.gis_income > 0 and _income(year) >= year.solvency_spending_outflow
        assert year.solvency_shortfall == 0
        assert not year.ruined


@MODES
def test_a_shortfall_is_what_the_benefits_leave_open(mode):
    results = _run(mode, target=30_000, savings=0)
    for year in results:
        assert year.solvency_shortfall == pytest.approx(30_000 - _income(year))
    assert not check_cash_flow_solvency_identity(results, {"start_year": START})


@MODES
def test_a_changing_gis_leaves_no_shortfall_behind(mode):
    """Savings fill the gap, so the withdrawal and the benefits pay for everything."""
    results = _run(mode, target=30_000, savings=200_000, cpp_monthly_estimated=200)
    assert len({round(year.gis_income) for year in results}) > 3
    for year in results:
        assert year.drawdown_income > 0
        assert year.solvency_shortfall == pytest.approx(0, abs=0.01)
