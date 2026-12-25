"""Issues #715 and #863: the retirement income goal counts all the money that pays for the year.

``max_after_tax_income`` left out CPP, OAS, workplace pensions, the GIS and the forced
withdrawals. A plan that lost OAS had to withdraw more, and only the withdrawal counted,
so losing OAS raised its score. Here a plan that pays its spending target scores that
target. No return, no inflation, and every amount is invented.
"""

import pytest

from objective import MAX_AFTER_TAX_INCOME
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_691_emergency_sale_tax import INCOME, MODES, OAS, couple, first_year, retired
from test_issue_787_property_sale_price import plain_rental
from test_issue_805_cash_check_decides import rental, retiree

# What the retired adult below receives before touching any savings: pension, QPP and OAS.
RECEIVED = 74_000 + 6_000 + OAS

# A dated expense, as the household document is mapped.
BILL = {'year': 2026, 'amount': -20_000, 'tax_treatment': 'post-tax'}

def score(*years):
    return MAX_AFTER_TAX_INCOME.evaluate(list(years))


def older(rrsp):
    """76 years old: a minimum leaves the RRIF whether it is needed or not."""
    return [{**retired('primary', 0, rrsp_balance=rrsp), 'birth_year': 1950}]


@MODES
def test_losing_oas_does_not_raise_the_score(mode):
    savings = {'rrsp_balance': 500_000, 'tfsa_balance': 500_000}
    taxed, free = (first_year(mode, [retired('primary', 74_000, **savings)], spending=100_000, order=order)
                   for order in (('rrsp', 'tfsa', 'non_reg'), ('tfsa', 'rrsp', 'non_reg')))
    assert taxed.oas_income < free.oas_income == pytest.approx(OAS)
    assert taxed.drawdown_net_delivered > free.drawdown_net_delivered
    assert score(taxed) == pytest.approx(100_000, abs=0.01)
    assert score(free) == pytest.approx(100_000, abs=0.01)


@MODES
def test_pensions_above_the_target_count_in_full(mode):
    year = first_year(mode, [retired('primary', 74_000)], spending=50_000)
    assert score(year) == pytest.approx(RECEIVED, abs=0.01)


@MODES
def test_the_supplement_for_low_incomes_counts(mode):
    results, _ = retiree(mode, 200_000, years=3, retirement_data={'spending_target': 12_500})
    assert results[-1].gis_income > 1_000
    assert score(*results) == pytest.approx(3 * 12_500, abs=0.01)


@MODES
def test_a_minimum_counts_only_for_what_it_pays_of_the_spending(mode):
    year = first_year(mode, older(1_000_000), spending=20_000)
    assert year.forced_withdrawal_reinvested > 20_000
    assert score(year) == pytest.approx(20_000, abs=0.01)


@MODES
def test_a_minimum_that_pays_another_bill_is_not_more_income(mode):
    """The yearly check takes 10,000 of the forced cash for a bill. A plan that pays the
    same bill from a TFSA must score the same."""
    forced = first_year(mode, older(1_000_000), spending=20_000, expense=10_000)
    assert forced.forced_withdrawal_to_spending == pytest.approx(20_000 - 6_000 - OAS + 10_000, abs=0.01)
    tfsa = first_year(mode, [retired('primary', 0, tfsa_balance=500_000)], spending=20_000, expense=10_000)
    assert score(forced) == pytest.approx(20_000, abs=0.01)
    assert score(tfsa) == pytest.approx(20_000, abs=0.01)


@MODES
def test_oas_that_a_sale_paid_back_is_not_lost_income(mode):
    """The sale's own money replaces the OAS, so the household spends as much as before."""
    home = first_year(mode, [retired('primary', 74_000)], properties=[plain_rental(300_000, 200_000)], spending=RECEIVED)
    assert home.oas_income < OAS - 1_000
    assert score(home) == pytest.approx(RECEIVED, abs=0.01)
    emergency = first_year(mode, couple(second={'rrsp_balance': 500_000}), spending=INCOME, expense=20_000)
    assert emergency.forced_liquidation_oas_taken_back > 1_000
    assert score(emergency) == pytest.approx(INCOME, abs=0.01)


@MODES
def test_spending_that_nobody_pays_lowers_the_score(mode):
    paid, short = (retiree(mode, tfsa)[0] for tfsa in (40_000, 10_000))
    assert short[0].spending_unpaid == pytest.approx(30_000)
    assert score(*paid) == pytest.approx(40_000)
    assert score(*short) == pytest.approx(10_000)


@MODES
def test_spending_paid_by_the_yearly_check_counts_unless_it_is_borrowed(mode):
    """The TFSA leaves 30,000 to find. A property sale pays for it, or a credit line lends it."""
    sold, _ = retiree(mode, 10_000, properties=[rental(100_000)])
    assert sold[0].drawdown_shortfall == pytest.approx(30_000)
    assert score(*sold) == pytest.approx(40_000)
    lent, _ = retiree(mode, 10_000, credit_facility_limit=100_000, credit_facility_rate=0.0)
    assert lent[0].credit_facility_balance == pytest.approx(30_000)
    assert score(*lent) == pytest.approx(10_000)


@MODES
def test_a_loan_that_pays_spending_and_a_bill_counts_as_spending_first(mode):
    """The TFSA pays 10,000 of the 40,000. The yearly check then needs 30,000 for spending
    and 20,000 for a bill. The credit line lends its limit of 25,000, and a property sale
    pays the other 25,000. The loan counts as spending, so only 5,000 of the sale does:
    10,000 + 5,000."""
    (year,), _ = retiree(mode, 10_000, properties=[rental(60_000)], cash_flows=[BILL],
                         credit_facility_limit=25_000, credit_facility_rate=0.0)
    assert year.drawdown_shortfall == pytest.approx(30_000)
    assert year.credit_facility_balance == pytest.approx(25_000)
    assert year.non_reg_balance == pytest.approx(60_000 - 25_000)
    assert year.spending_unpaid == 0
    assert score(year) == pytest.approx(15_000)


@MODES
def test_a_loan_that_only_pays_a_bill_takes_nothing_off_the_score(mode):
    """The TFSA pays all the spending, and the credit line lends 20,000 for a bill."""
    (year,), _ = retiree(mode, 40_000, cash_flows=[BILL],
                         credit_facility_limit=20_000, credit_facility_rate=0.0)
    assert year.credit_facility_balance == pytest.approx(20_000)
    assert score(year) == pytest.approx(40_000)


@MODES
@pytest.mark.parametrize('order, expected', [(['tfsa', 'non_reg'], 40_000), (['tfsa'], 20_000)])
def test_an_order_that_leaves_out_an_account_can_score_lower(mode, order, expected):
    """Both plans spend 40,000, pay a bill of 20,000, borrow 20,000 and end with nothing. When
    the order names both accounts, the withdrawal pays the spending, so the loan is for the bill.
    When it names the TFSA alone, the yearly check pays both, and its loan counts as spending first."""
    (year,), _ = retiree(mode, 10_000, cash_flows=[BILL],
                         credit_facility_limit=20_000, credit_facility_rate=0.0,
                         retirement_data={'spending_target': 40_000, 'oas_annual_max': 0.0, 'drawdown_order': order},
                         portfolio_data={'accounts': {'non_reg': {'balance': 30_000, 'cost_basis': 30_000}}})
    assert year.credit_facility_balance == pytest.approx(20_000)
    assert year.non_reg_balance == year.total_tfsa == 0
    assert year.solvency_covered == pytest.approx(year.solvency_shortfall)
    assert score(year) == pytest.approx(expected)


@MODES
def test_spending_paid_from_savings_outside_the_withdrawal_order_counts(mode):
    """The declared order names the TFSA alone. The yearly check sells other investments
    for the missing 30,000, and `drawdown_shortfall` is 0 because that sale can pay for all of it."""
    (year,), _ = retiree(mode, 10_000, retirement_data={'spending_target': 40_000, 'oas_annual_max': 0.0, 'drawdown_order': ['tfsa']},
                         portfolio_data={'accounts': {'non_reg': {'balance': 100_000, 'cost_basis': 100_000}}})
    assert year.drawdown_shortfall == 0
    assert year.non_reg_balance == pytest.approx(70_000)
    assert score(year) == pytest.approx(40_000)


@MODES
def test_every_withdrawal_order_scores_what_it_pays(mode):
    """Issue #863: each order pays 55,000 a year and none loses OAS. The forced minimum was
    left out, so the order that empties the RRSP first scored 43,607.75 more on main."""
    person = {'role': 'primary', 'id': 'primary', 'gross_income': 0, 'birth_year': 1954, 'retirement_age': 65,
              'cpp_monthly_estimated': 800, 'pension_income_annual': 20_000, 'rrsp_room_accumulated': 0,
              'tfsa_room_accumulated': 0, 'rrsp_balance': 300_000, 'tfsa_balance': 200_000}
    years, spending = 25, 55_000
    for order in (['rrsp', 'non_reg', 'tfsa'], ['tfsa', 'non_reg', 'rrsp'],
                  ['rrsp_bracket_fill', 'tfsa', 'non_reg', 'rrsp'], ['non_reg', 'tfsa', 'rrsp']):
        results = FamilySimulation(SimulationConfig(
            projection_years=years, start_year=2026, investment_return=0.05, inflation=0.02, salary_growth=0.0,
            mortgage_balance=0, mortgage_rate=0.05, amortization_years=25, margin_available=0, children=[],
            time_step=mode, family_members=[dict(person)], savings_rate=0.0, house_value=0, non_reg_yield_rate=0.02,
            portfolio_data={'accounts': {'non_reg': {'balance': 400_000, 'cost_basis': 240_000}}},
            retirement_data={'spending_target': spending, 'oas_annual_max': OAS, 'oas_clawback_threshold': 95_323.0,
                             'drawdown_order': order})).run()
        assert sum(r.forced_withdrawal_to_spending for r in results) > 200_000
        assert score(*results) == pytest.approx(years * spending, abs=0.01)
