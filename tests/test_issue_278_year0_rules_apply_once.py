"""Issue #278: year-0 cash must not make a monthly run apply year 0's rules twice.

Placing the cash used to take a whole extra year-0 step, so the year's rules ran
twice: a loan and an installment plan were paid twice, and a tuition credit was
counted twice. The figures below apply each year's rules once. None of
them depends on how the cash is invested, so the yearly run gives the same.

Figures are fabricated round numbers (DP#4/DP#15).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy

# One year of a 40,000 loan at 3%, paid 700 a month.
LOAN_AFTER_ONE_YEAR = 40_000.0 * 1.03 - 12 * 700.0
# 2,640 of credit on 12,000 of tuition, less the 1,974 of tax it offsets (the
# Quebec deduction for workers, #341, takes 900 off the 15,000 Quebec base).
TUITION_CREDIT_LEFT = 666.0

ALL_NON_REGISTERED = AllocationStrategy(
    name='non_registered', spousal_splitting=False, rrsp_pct=0.0, spousal_rrsp_pct=0.0,
    tfsa_pct=0.0, fhsa_pct=0.0, resp_pct=0.0, non_reg_pct=1.0)


TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
YEAR_0_CASH = pytest.mark.parametrize('margin, cash', [
    pytest.param(20_000.0, {'lump_sum': 20_000.0}, id='lump_sum'),
    pytest.param(0.0, {'free_cash': 20_000.0}, id='free_cash')])


def _run(time_step, margin, cash, tuition, **obligations):
    config = SimulationConfig(
        projection_years=3, start_year=2026, time_step=time_step, province='quebec',
        savings_rate=0.0, investment_return=0.05, non_reg_yield_rate=0.0,
        living_costs=5_000.0, margin_available=margin,
        house_value=500_000.0, mortgage_balance=100_000.0, mortgage_rate=0.05,
        family_members=[{
            'role': 'primary', 'gross_income': 15_000.0, 'birth_year': 1995,
            'rrsp_room_accumulated': 0.0, 'tfsa_room_accumulated': 0.0,
            'tuition_by_year': tuition}],
        **obligations)
    return FamilySimulation(config, strategy=ALL_NON_REGISTERED,
                            use_readvanceable=False, **cash).run()


@TIME_STEPS
@YEAR_0_CASH
def test_year_0_pays_the_loan_and_carries_the_tuition_credit_once(time_step, margin, cash):
    first = _run(time_step, margin, cash, tuition={2026: 12_000.0}, consumer_loans=[{
        'id': 'car', 'kind': 'car_loan', 'balance': 40_000.0, 'rate': 0.03,
        'payment_monthly': 700.0, 'amortization_years': 10}])[0]
    assert (first.consumer_loan_balance, first.primary_tuition_carryforward) == (
        pytest.approx(LOAN_AFTER_ONE_YEAR), pytest.approx(TUITION_CREDIT_LEFT))


@TIME_STEPS
@YEAR_0_CASH
def test_year_0_pays_the_installment_plan_once(time_step, margin, cash):
    """30 payments of 100 from August 2026: 5 in 2026, 12 in 2027,
    12 in 2028 and the last one in January 2029."""
    results = _run(time_step, margin, cash, tuition={}, installments=[{
        'id': 'plan', 'owner': 'primary', 'description': 'fabricated plan',
        'start_date': '2026-08-01', 'monthly_amount': 100.0, 'number_of_payments': 30,
        'final_payment': 0.0, 'rate': 0, 'non_discretionary': True}])
    assert [r.installment_payment for r in results] == pytest.approx([500.0, 1_200.0, 1_200.0])
    assert [r.installment_balance for r in results] == pytest.approx([2_500.0, 1_300.0, 100.0])
