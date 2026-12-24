"""Issue #663: buying a property later with a mortgage, checked by hand.

Every expected amount is calculated by hand in the test. See
``second_property_household`` for the household.
"""

import pytest

from second_property_household import (
    BUY, CLOSING_COSTS, LOAN, RENT, RENTAL_EXPENSES, SELL, START, VALUE,
    accounts, config, household, net_worth, run, second_property, without_it,
)
from simulation import FamilySimulation


@pytest.fixture(scope='module')
def never():
    return without_it()


def test_the_accounts_pay_the_down_payment_the_costs_and_the_first_payments(never):
    """100,000 down, 10,000 of costs and 12,000 of payments make 122,000."""
    bought = run(household(second_property(loan=LOAN)))
    spent = (VALUE - LOAN) + CLOSING_COSTS + LOAN / 25
    assert spent == 122_000
    assert accounts(never[BUY]) - accounts(bought[BUY]) == pytest.approx(
        spent, abs=0.01)


def test_with_cash_the_accounts_pay_the_whole_price(never):
    bought = run(household(second_property()))
    assert accounts(never[BUY]) - accounts(bought[BUY]) == pytest.approx(
        410_000, abs=0.01)


@pytest.mark.parametrize('loan', [None, LOAN])
def test_net_worth_counts_the_debt_once_until_it_is_repaid_and_after(never, loan):
    """The loan is repaid over five years, from 2028 to 2032.

    Buying costs 10,000. Everything else moves from the accounts to the
    property, so net worth stays 10,000 lower in every year.
    """
    bought = run(household(second_property(loan=loan, years=5)))
    for year in range(BUY, START + 10):
        assert net_worth(bought[year]) - net_worth(never[year]) == pytest.approx(
            -CLOSING_COSTS, abs=0.01), year


def test_the_property_counts_in_full_and_its_debt_apart(never):
    """60,000 a year leaves 240,000 at the end of 2028 and nothing in 2032."""
    bought = run(household(second_property(loan=LOAN, years=5)))
    owed = {2028: 240_000, 2029: 180_000, 2030: 120_000, 2031: 60_000, 2032: 0,
            2033: 0}
    for year, balance in owed.items():
        assert bought[year].total_debt - never[year].total_debt == pytest.approx(
            balance, abs=0.01), year
        assert bought[year].total_assets - accounts(bought[year]) == pytest.approx(
            VALUE, abs=0.01), year


# Salaries of 118,000 and 96,000, each with half of the 22,000 of net rent.
# The rate on the next dollar at each income, with the 16.5% federal
# abatement of a Quebec resident. A year's interest moves the first adult from
# 129,000 to 121,500 and the second from 107,000 to 99,500, and no bracket
# starts or ends in between (117,045 to 132,245, and 58,523 to 108,680).
# https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
# https://www.revenuquebec.ca/en/individuals/income-tax-rates/
FIRST_RATE = 0.26 * (1 - 0.165) + 0.24
SECOND_RATE = 0.205 * (1 - 0.165) + 0.19


def test_the_rent_pays_the_interest_once():
    """Interest is 5% of 300,000, so 15,000. It lowers the tax, not the income.

    Each owner has half of the 22,000 of net rent and of the 15,000. The payment
    itself is charged with the household's other debts.
    """
    cash = run(household(second_property('rental')))
    owed = run(household(second_property('rental', loan=LOAN, rate=0.05)))
    interest, rent = LOAN * 0.05, RENT - RENTAL_EXPENSES
    assert (interest, rent) == (15_000, 22_000)
    saved = interest / 2 * (FIRST_RATE + SECOND_RATE)
    assert saved == pytest.approx(6_137.0625)
    assert owed[BUY].after_tax_income - cash[BUY].after_tax_income == pytest.approx(
        saved, abs=0.01)
    assert owed[BUY].debt_service > interest
    down = VALUE - LOAN
    assert accounts(cash[BUY]) - accounts(owed[BUY]) == pytest.approx(
        down - VALUE + owed[BUY].debt_service - saved, abs=0.01)


@pytest.mark.parametrize('sold', [False, True])
def test_the_state_and_the_yearly_result_agree(sold):
    doc = household(second_property(loan=LOAN, sold=sold))
    for years in range(1, SELL - START + 3):
        sim = FamilySimulation(config(doc, years))
        last = sim.run()[-1]
        summary = sim.summary()
        assert summary['total_debt'] == pytest.approx(last.total_debt, abs=0.01), years
        assert summary['total_assets'] == pytest.approx(
            last.total_assets, abs=0.01), years
        assert summary['net_assets'] == pytest.approx(net_worth(last), abs=0.01), years


def test_a_sale_that_leaves_less_than_the_debt_is_paid_by_the_accounts(never):
    """400,000 borrowed, and 16,000 repaid each year for four years.

    The 336,000 left and 90,000 of selling costs are 26,000 more than the price.
    The TFSA pays the 26,000, and no account goes below zero.
    """
    sold = run(household(second_property(
        loan=VALUE, sold=True, selling_costs=90_000)))
    missing = (VALUE - 4 * 16_000) + 90_000 - VALUE
    assert missing == 26_000
    assert sold[SELL].non_reg_balance >= 0
    assert (never[SELL].total_tfsa - sold[SELL].total_tfsa == pytest.approx(
        CLOSING_COSTS + 4 * 16_000 + missing, abs=0.01))
