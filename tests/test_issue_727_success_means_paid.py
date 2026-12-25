"""Issue #727: a plan meets its targets when every bill is paid, also when savings pay it.

``max_probability_success`` failed a plan as soon as the yearly cash check found
a gap, even when savings or credit covered it. Every test runs the engine.
"""

import pytest

from liquidation_waterfall import summarize_solvency
from objective import MAX_PROBABILITY_SUCCESS
from simulation import FamilySimulation
from simulation_config import SimulationConfig


def _run(*, savings, living_costs=0.0, spending_target=None, income=0,
         birth_year=1955, credit_limit=0.0):
    retirement = {} if spending_target is None else {'spending_target': spending_target}
    return FamilySimulation(SimulationConfig(
        projection_years=5, start_year=2026, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0,
        house_value=500_000, mortgage_balance=0, mortgage_rate=0.05,
        amortization_years=25, margin_available=0, children=[],
        living_costs=living_costs, savings_rate=0.0,
        credit_facility_limit=credit_limit, credit_facility_rate=0.0,
        family_members=[{'role': 'primary', 'id': 'primary',
                         'gross_income': income, 'birth_year': birth_year,
                         'retirement_age': 65, 'cpp_monthly_estimated': 0}],
        portfolio_data={'accounts': {'non_reg': {
            'balance': savings, 'cost_basis': savings}}},
        retirement_data=retirement)).run()


def _worker(savings):
    """After tax, a pay of 60,000 leaves 3,263 a year missing."""
    return _run(savings=savings, living_costs=50_000, income=60_000,
                birth_year=1990)


def test_a_gap_that_savings_cover_is_a_success():
    results = _worker(savings=40_000)
    assert all(r.solvency_shortfall > 0 for r in results)
    assert not any(r.ruined for r in results)
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 1.0


def test_a_bill_that_stays_unpaid_is_a_failure():
    """The savings last two years, then part of the third year's bills."""
    results = _worker(savings=8_000)
    assert [r.ruined for r in results] == [False, False, True, True, True]
    assert results[2].solvency_covered > 0
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 0.0


def test_retirement_spending_paid_by_credit_is_a_success():
    """The accounts can't pay the spending target, but the credit line can."""
    results = _run(savings=0.0, living_costs=30_000, spending_target=40_000,
                   credit_limit=300_000)
    assert all(r.drawdown_shortfall > 0 for r in results)
    assert not any(r.ruined for r in results)
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 1.0


@pytest.mark.parametrize('living_costs', [0.0, 30_000])
def test_retirement_spending_that_nobody_pays_is_a_failure(living_costs):
    """The cash check charges the target, with or without living costs (#648)."""
    results = _run(savings=20_000, living_costs=living_costs, spending_target=40_000)
    assert all(r.solvency_shortfall > r.solvency_covered for r in results)
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 0.0


def test_a_plan_that_was_not_checked_has_no_verdict():
    """It can't miss a target it never declared, so its score says nothing. The
    solvency summary, which every report reads, says that it was not checked."""
    results = _run(savings=40_000, income=60_000, birth_year=1990,
                   living_costs=None)
    solvency = summarize_solvency(results)
    assert solvency['engaged'] is False
    assert solvency['unchecked_reason'] is not None
