"""Issue #639: a forced RRIF or LIF minimum pays the year's debts first.

A pension covers the spending, but not the mortgage payment. The minimum was
invested while the household borrowed for the payment. Every test runs the engine.
"""

import pytest

from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from tax_data import TaxDataProvider

START = 2041
PENSION = 40_000.0
SPENDING = 30_000.0
FUND = 500_000.0


def _run(plan, *, mortgage=200_000.0, spending=SPENDING, time_step='yearly',
         years=6):
    """A retired couple, 0% return. ``plan`` holds the first adult's savings."""
    rrif = FUND if plan == 'rrif' else 0.0
    lira = {'balance': FUND if plan == 'lif' else 0.0, 'birth_year': 1969,
            'jurisdiction': 'quebec', 'reference_rate': 0.06}
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0,
        house_value=600_000, mortgage_balance=mortgage, mortgage_rate=0.05,
        amortization_years=13, margin_available=0, children=[], lira_data=lira,
        living_costs=SPENDING, time_step=time_step,
        credit_facility_limit=300_000.0, credit_facility_rate=0.0,
        family_members=[
            {'role': 'primary', 'gross_income': 0, 'birth_year': 1969,
             'retirement_age': 65, 'rrsp_balance': rrif,
             'cpp_monthly_estimated': 0, 'pension_income_annual': PENSION},
            {'role': 'spouse', 'gross_income': 0, 'birth_year': 1971,
             'retirement_age': 65, 'cpp_monthly_estimated': 0,
             'pension_income_annual': 0}],
        portfolio_data={'non_registered_balance': 0.0},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0})
    return FamilySimulation(cfg).run()


def _after_tax(minimum, year):
    """What is left of the minimum, taxed on top of the pension."""
    provider = TaxDataProvider()
    provider.indexation_rate = 0.0
    brackets = provider.get_combined_brackets(year, 'quebec')
    return minimum - (tax_on_income(PENSION + minimum, brackets)
                      - tax_on_income(PENSION, brackets))


def _forced_years(plan, results):
    """(calendar year, previous year, this year, minimum) for each forced year."""
    fund = 'primary_rrsp' if plan == 'rrif' else 'lif_balance'
    rows = [(START + r.year - 1, prev, r, getattr(prev, fund) - getattr(r, fund))
            for prev, r in zip(results, results[1:])
            if getattr(prev, fund) - getattr(r, fund) > 0]
    assert len(rows) >= 4
    return rows


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('plan', ['rrif', 'lif'])
@pytest.mark.parametrize('mortgage', [200_000.0, 350_000.0])
def test_the_minimum_pays_the_mortgage_before_it_is_invested(
        plan, mortgage, time_step):
    """It covers the whole gap with the small mortgage, and part with the big one."""
    results = _run(plan, mortgage=mortgage, time_step=time_step)
    for year, prev, r, minimum in _forced_years(plan, results):
        gap = SPENDING + r.debt_service - PENSION
        cash = _after_tax(minimum, year)
        assert (gap < cash) == (mortgage == 200_000)
        paid = min(gap, cash)
        assert (r.credit_facility_balance - prev.credit_facility_balance
                == pytest.approx(gap - paid, abs=0.01)), year
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            cash - paid, abs=0.01), year
        assert r.non_reg_acb == pytest.approx(r.non_reg_balance, abs=0.01)


@pytest.mark.parametrize('plan', ['rrif', 'lif'])
def test_spending_is_paid_once_when_it_also_needs_the_minimum(plan):
    """Spending is 45,000: the minimum pays 5,000 of it, then the mortgage."""
    results = _run(plan, spending=45_000.0)
    for year, prev, r, minimum in _forced_years(plan, results):
        gap = 45_000.0 + r.debt_service - PENSION
        cash = _after_tax(minimum, year)
        paid = min(gap, cash)
        assert (r.credit_facility_balance - prev.credit_facility_balance
                == pytest.approx(gap - paid, abs=0.01)), year
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            cash - paid, abs=0.01), year


@pytest.mark.parametrize('plan', ['rrif', 'lif'])
def test_without_a_debt_it_is_invested_as_before(plan):
    results = _run(plan, mortgage=0.0)
    for year, prev, r, minimum in _forced_years(plan, results):
        assert r.credit_facility_balance == 0
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            _after_tax(minimum, year), abs=0.01), year


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('plan', ['rrif', 'lif'])
def test_nothing_is_paid_twice_when_spending_takes_the_whole_minimum(
        plan, time_step):
    """Spending is 80,000, so no forced cash is left for the mortgage.

    What the household has to pay equals what it received and borrowed.
    """
    results = _run(plan, spending=80_000.0, time_step=time_step)
    for year, prev, r, _ in _forced_years(plan, results):
        cash = (r.forced_rrif_withdrawal + r.lif_withdrawal
                - r.forced_withdrawal_tax)
        assert cash > 0
        assert r.forced_withdrawal_to_spending == pytest.approx(cash, abs=0.01)
        assert r.forced_withdrawal_reinvested == pytest.approx(0, abs=0.01)
        assert r.non_reg_balance == pytest.approx(0, abs=0.01), year
        borrowed = r.credit_facility_balance - prev.credit_facility_balance
        assert (PENSION + cash + r.drawdown_net_delivered + borrowed
                == pytest.approx(80_000.0 + r.debt_service, abs=0.01)), year
