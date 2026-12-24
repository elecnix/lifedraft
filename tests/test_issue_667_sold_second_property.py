"""Issue #667: a sold property stops its rent, its costs, its mortgage and its debt.

Every expected amount is calculated by hand in the test. See
``second_property_household`` for the household.
"""

import pytest

from second_property_household import (
    BUY, CLOSING_COSTS, LOAN, SELL, SELLING_COSTS, VALUE,
    accounts, household, net_worth, run, second_property, without_it,
)

AFTER = range(SELL + 1, SELL + 4)


@pytest.fixture(scope='module')
def never():
    return without_it()


@pytest.mark.parametrize('loan', [None, LOAN])
@pytest.mark.parametrize('kind', ['recreational', 'rental'])
def test_after_the_sale_the_years_are_those_of_a_household_without_it(
        never, kind, loan):
    sold = run(household(second_property(kind, loan=loan, sold=True)))
    for year in AFTER:
        assert sold[year].after_tax_income == pytest.approx(
            never[year].after_tax_income, abs=0.01), year
        assert sold[year].debt_service == 0, year
        assert sold[year].total_debt == 0, year
        assert sold[year].second_property_mortgage_balance == 0, year


def test_the_rent_is_received_for_the_whole_year_of_the_sale():
    kept = run(household(second_property('rental')))
    sold = run(household(second_property('rental', sold=True)))
    assert sold[SELL].after_tax_income == pytest.approx(
        kept[SELL].after_tax_income, abs=0.01)


def test_the_sale_repays_the_balance_left_that_year(never):
    """Four payments of 12,000 leave 252,000 of the 300,000 at the end of 2031.

    The accounts have paid the down payment of 100,000, the closing costs of
    10,000 and the four payments. The sale brings 400,000 less 20,000 of costs
    and the 252,000.
    """
    sold = run(household(second_property(loan=LOAN, sold=True)))
    balance = LOAN - 4 * 12_000
    paid = (VALUE - LOAN) + CLOSING_COSTS + 4 * 12_000
    received = VALUE - SELLING_COSTS - balance
    assert (balance, paid, received) == (252_000, 158_000, 128_000)
    for year in (SELL, *AFTER):
        assert accounts(sold[year]) - accounts(never[year]) == pytest.approx(
            received - paid, abs=0.01), year


@pytest.mark.parametrize('loan', [None, LOAN])
def test_net_worth_falls_only_by_the_selling_costs(never, loan):
    """There is no gain, so no tax. The purchase already cost 10,000."""
    sold = run(household(second_property(loan=loan, sold=True)))
    for year in (SELL, *AFTER):
        assert net_worth(sold[year]) - net_worth(never[year]) == pytest.approx(
            -CLOSING_COSTS - SELLING_COSTS, abs=0.01), year


def test_the_yearly_costs_are_paid_until_the_end_of_the_sale_year(never):
    """6,000 a year from 2028 to 2031 is 24,000."""
    sold = run(household(second_property(sold=True, yearly_costs=6_000)))
    years_owned = SELL - BUY + 1
    assert years_owned * 6_000 == 24_000
    for year in (SELL, *AFTER):
        assert net_worth(sold[year]) - net_worth(never[year]) == pytest.approx(
            -CLOSING_COSTS - SELLING_COSTS - 24_000, abs=0.01), year
