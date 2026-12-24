"""Issue #663, point 4: a rental bought with a mortgage pays its interest once.

The mortgage payment already contains the interest. The rent paid it a second
time, because it was taken off the household's income as well as off its tax.

Every expected amount is calculated by hand. See ``calculator_household``.
"""

import pytest

from calculator_household import START, accounts, home_loan, household, run
from second_property_household import (
    BUY, LOAN, RENT, RENTAL_EXPENSES, owed_at_the_start, second_property,
)

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
INTEREST = LOAN * 5 // 100

# Salaries of 118,000 and 96,000, each with half of the 22,000 of net rent.
# The rate on the next dollar at each income, with the 16.5% federal
# abatement of a Quebec resident. A year's interest moves the first adult from
# 129,000 to 121,500 and the second from 107,000 to 99,500, and no bracket
# starts or ends in between (117,045 to 132,245, and 58,523 to 108,680).
# https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
# https://www.revenuquebec.ca/en/individuals/income-tax-rates/
FIRST_RATE = 0.26 * (1 - 0.165) + 0.24
SECOND_RATE = 0.205 * (1 - 0.165) + 0.19


def tax_saved(interest):
    """Each adult deducts half of the interest."""
    return interest / 2 * (FIRST_RATE + SECOND_RATE)


@TIME_STEPS
def test_the_rent_pays_the_interest_once(time_step):
    """The interest lowers the tax, and the payment is charged with the debts."""
    cash = run(household(second_property('rental')), time_step=time_step)
    owed = run(household(second_property('rental', loan=LOAN, rate=0.05)),
               time_step=time_step)
    assert (INTEREST, RENT - RENTAL_EXPENSES) == (15_000, 22_000)
    assert tax_saved(INTEREST) == pytest.approx(6_137.0625)
    assert owed[BUY].rental_interest_deductible == pytest.approx(INTEREST, abs=0.01)
    assert owed[BUY].after_tax_income - cash[BUY].after_tax_income == pytest.approx(
        6_137.0625, abs=0.01)
    assert owed[BUY].debt_service > INTEREST


@TIME_STEPS
def test_each_later_year_costs_the_interest_and_the_principal_less_the_tax(time_step):
    """The loan is repaid over five years, and then it costs nothing."""
    cash = run(household(second_property('rental')), time_step=time_step)
    owed = run(household(second_property('rental', loan=LOAN, rate=0.05, years=5)),
               time_step=time_step)
    repaid = 0
    for year in range(BUY + 1, START + 10):
        interest = owed[year].rental_interest_deductible
        principal = owed[year - 1].total_debt - owed[year].total_debt
        repaid += principal
        left_the_accounts = ((accounts(owed[year - 1]) - accounts(owed[year]))
                             - (accounts(cash[year - 1]) - accounts(cash[year])))
        assert left_the_accounts == pytest.approx(
            interest + principal - tax_saved(interest), abs=0.01), year
    assert repaid == pytest.approx(owed[BUY].total_debt, abs=0.01)
    assert owed[BUY + 5].rental_interest_deductible == 0


def test_an_owner_of_half_deducts_the_interest_on_their_half():
    """The first adult owns half with a child, so owes 150,000 of the loan.

    The interest on it is 7,500, and they deduct it all.
    """
    owner = {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'ca', 'pct': 0.5}]}
    cash = run(household(second_property('rental', owner=owner)))
    owed = run(household(second_property('rental', loan=LOAN, rate=0.05, owner=owner)))
    assert owed[BUY].rental_interest_deductible == pytest.approx(7_500, abs=0.01)
    assert owed[BUY].after_tax_income - cash[BUY].after_tax_income == pytest.approx(
        7_500 * FIRST_RATE, abs=0.01)


def test_a_rental_mortgaged_at_the_start_pays_its_interest_once():
    """Its payment is 24,000 a year and contains the interest, which lowers the tax."""
    loan = {**owed_at_the_start(monthly=2_000), 'rate': 0.05}
    rental = second_property('rental', bought=False)
    clear = run(household(rental, loans=[home_loan()]))[START]
    owing = run(household(rental, loans=[home_loan(), loan]))[START]
    assert owing.debt_service - clear.debt_service == pytest.approx(24_000, abs=0.01)
    assert accounts(clear) - accounts(owing) == pytest.approx(
        24_000 - tax_saved(owing.second_property_mortgage_interest), abs=0.01)
