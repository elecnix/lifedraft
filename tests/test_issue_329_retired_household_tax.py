"""Issue #329, through the program: what a retired household pays in its first year.

``test_issue_329_retirement_return.py`` works out the expected tax from the official forms.
Here the same households go through the yearly and the monthly projection. The tests marked
as expected failures stay red until the projection uses ``retired_returns``.
"""
import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])
NOT_WIRED = pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="#329: the projection doesn't use retired_returns yet")


def person(role, birth_year, public_pension=0.0, employer_pension=0.0, **kw):
    return {'role': role, 'id': role, 'birth_year': birth_year, 'gross_income': 0,
            'retirement_age': 60, 'cpp_monthly_estimated': public_pension / 12,
            'pension_income_annual': employer_pension,
            'rrsp_balance': 0, 'tfsa_balance': 200_000, **kw}


def first_year(members, spending, step, year=2026, oas=None, properties=(), loans=()):
    cfg = SimulationConfig.from_dict({
        'family': {'members': members, 'children': []},
        'accounts': {'resp_current_balance': 0},
        'assumptions': {'start_year': year, 'projection_years': 1, 'investment_return': 0.0,
                        'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True,
                        'time_step': step},
        'property': {'house_value': 0, 'mortgage_balance': 0, 'mortgage_rate': 0.0,
                     'amortization_years': 1, 'margin_available': 0, 'ltv_max': 0.8,
                     'heloc_readvance': False},
        'savings': {'rate': 0},
        # The projection reports after_tax_income only for a declared budget.
        'household_budget': {'living_costs': 1_000},
        'retirement': {'spending_target': spending, 'rrif_conversion_age': 71,
                       **({} if oas is None else {'oas_annual_max': oas})},
        'tax': {'province': 'qc'},
    })
    cfg.properties = list(properties)
    cfg.private_loans = list(loans)
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False,
                            deduct_later=False).run()[0]


def tax_on_benefits(result, spending):
    """With no taxable withdrawal, the savings used exceed the gap by exactly the tax."""
    assert result.drawdown_taxable == 0
    benefits = result.cpp_income + result.oas_income + result.pension_income
    return result.drawdown_net_delivered - (spending - benefits)


def cffp_retiree(step):
    spending = 50_000
    return tax_on_benefits(
        first_year([person('primary', 1959, 8_900, 26_000)], spending, step,
                   year=2024, oas=8_618), spending)


@STEPS
@NOT_WIRED
def test_a_retiree_pays_tax_on_their_pensions(step):
    assert cffp_retiree(step) == pytest.approx(4_760.80, abs=0.01)


@STEPS
@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="#338: nobody can declare that they live alone")
def test_the_cffp_retiree_who_lives_alone(step):
    assert cffp_retiree(step) == pytest.approx(4_472, abs=50)


@STEPS
def test_a_couple_with_public_pensions_only_owes_nothing(step):
    """Green before and after. On brackets alone they would owe 11,359."""
    r = first_year([person('primary', 1960, 14_400), person('spouse', 1960, 12_000)],
                   70_000, step)
    assert r.cpp_income + r.oas_income == pytest.approx(23_308 + 20_908)
    assert tax_on_benefits(r, 70_000) == pytest.approx(0, abs=0.01)


@STEPS
@NOT_WIRED
def test_a_couple_with_employer_pensions(step):
    r = first_year([person('primary', 1960, 14_400, 30_000),
                    person('spouse', 1960, 12_000, 20_000)], 110_000, step)
    assert tax_on_benefits(r, 110_000) == pytest.approx(11_789.23, abs=0.01)


@STEPS
@NOT_WIRED
def test_small_rrsp_withdrawals_owe_nothing(step):
    """15,000 each, under both basic amounts (16,452 and 18,952)."""
    r = first_year([person('primary', 1966, rrsp_balance=300_000, tfsa_balance=0),
                    person('spouse', 1966, rrsp_balance=300_000, tfsa_balance=0)],
                   30_000, step)
    assert r.drawdown_net_delivered == pytest.approx(30_000, abs=1)
    assert r.drawdown_taxable == pytest.approx(30_000, abs=1)


@STEPS
@NOT_WIRED
def test_a_pension_takes_back_oas_in_a_year_without_a_withdrawal(step):
    """15% of what exceeds 95,323: 8,908 - 2,037.75."""
    r = first_year([person('primary', 1960, 0, 100_000)], 50_000, step)
    assert r.oas_income == pytest.approx(6_870.25, abs=0.01)


@STEPS
@NOT_WIRED
def test_a_retired_landlord_uses_their_basic_amounts(step):
    """Rent of 12,000 and OAS of 8,908 are under the basic and age amounts: no tax."""
    rent = {'id': 'rental', 'kind': 'rental', 'net_equity': 200_000, 'rental': {
        'gross_rent_annual': 12_000, 'expenses_annual': 0, 'mortgage_interest_annual': 0,
        'owner_roles': {'primary': 1.0}}}
    r = first_year([person('primary', 1960)], 10_000, step, properties=[rent])
    assert r.after_tax_income == pytest.approx(12_000, abs=0.01)


@STEPS
@NOT_WIRED
def test_loan_interest_between_two_retired_adults_costs_no_tax(step):
    """5,000 of interest: the lender stays under their basic amounts, and no cash leaves
    the household."""
    loan = {'id': 'loan', 'lender': 'primary', 'borrower': 'spouse', 'rate': 0.05,
            'principal': 100_000, 'use': 'investment', 'repayment': 'interest_only',
            'interest': 'paid'}
    r = first_year([person('primary', 1960), person('spouse', 1960)], 20_000, step,
                   loans=[loan])
    assert r.after_tax_income == pytest.approx(0, abs=0.01)
