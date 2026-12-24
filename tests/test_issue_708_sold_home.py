"""Issue #708: a home that is sold stops its mortgage payments.

The sale already repaid the balance, but the schedule kept charging its payments
and, with a readvanceable mortgage, kept lending back the principal.

Every expected amount is calculated by hand. See ``calculator_household``.
"""

import pytest

import rule_registry
from calculator_household import (
    HOME, SELL, SELLING_COSTS, START, accounts, home_loan, household, net_worth,
    run, sell_the_home,
)
from trajectory_invariants import InvariantBreachedError

AFTER = range(SELL + 1, SELL + 4)
DRAWN = 40_000
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def home_line(drawn):
    """A readvanceable line on the home. What is drawn paid for spending."""
    return {'id': 'home_line', 'owner': home_loan()['owner'], 'kind': 'heloc',
            'balance': {'amount': drawn, 'as_of': '2026-06-30'}, 'rate': 0.05,
            'rate_type': 'variable', 'limit': 100_000, 'readvanceable': True,
            'capitalize_interest': False, 'collateral': 'principal_residence',
            'deductibility': {'investment_portion': 0.0, 'personal_portion': 1.0}}


@TIME_STEPS
def test_no_payment_after_the_sale(time_step):
    sold = run(sell_the_home(household(loans=[home_loan()])), time_step=time_step)
    # 555 a month, for the whole year of the sale.
    assert sold[SELL].debt_service == pytest.approx(12 * 555, abs=60)
    for year in AFTER:
        r = sold[year]
        assert (r.debt_service, r.mortgage_payment, r.mortgage_interest,
                r.mortgage_principal, r.total_debt) == (0, 0, 0, 0, 0), year


@TIME_STEPS
def test_after_the_sale_the_years_are_those_of_a_home_without_a_mortgage(time_step):
    sold = run(sell_the_home(household(loans=[home_loan()])), time_step=time_step)
    paid_off = run(sell_the_home(household()), time_step=time_step)
    for year in AFTER:
        assert (accounts(sold[year]) - accounts(sold[year - 1])) == pytest.approx(
            accounts(paid_off[year]) - accounts(paid_off[year - 1]), abs=0.01), year


@TIME_STEPS
def test_no_money_is_borrowed_back_after_the_sale(time_step):
    """There is no return, so the investment can only grow by borrowing."""
    doc = sell_the_home(household(loans=[home_loan(), home_line(0)]))
    sold = run(doc, time_step=time_step, use_readvanceable=True)
    assert sold[SELL].sm_readvanced > 0
    for year in AFTER:
        assert sold[year].sm_readvanced == 0, year
        assert sold[year].sm_heloc_balance == 0, year
        assert sold[year].sm_investment_balance <= sold[SELL].sm_investment_balance, year


@TIME_STEPS
@pytest.mark.parametrize('gain', [0, 200_000])
@pytest.mark.parametrize('readvanceable', [False, True])
def test_the_sale_adds_the_home_less_the_costs_and_the_tax(time_step, gain, readvanceable):
    """Net worth doesn't count the home until it is sold."""
    def plan(sold):
        doc = household(loans=[home_loan(), home_line(DRAWN)] if readvanceable else [home_loan()])
        home = next(p for p in doc['properties'] if p['kind'] == 'principal')
        home['acb'] = HOME - gain
        if gain:  # never designated, so the whole gain is taxable
            home['designated_principal_residence_years'] = []
        return run(sell_the_home(doc) if sold else doc, time_step=time_step,
                   use_readvanceable=readvanceable)
    kept, sold = plan(False), plan(True)
    tax = sold[SELL].principal_sale_disposition_tax
    assert (tax > 0) == (gain > 0)
    if readvanceable:
        before = kept[SELL]
        assert before.total_debt - before.mortgage_balance > DRAWN
        assert before.sm_heloc_balance > 0
    assert sold[SELL].total_debt == 0
    assert net_worth(sold[SELL]) - net_worth(kept[SELL]) == pytest.approx(
        HOME - SELLING_COSTS - tax, abs=0.01)


def test_a_mortgage_left_after_a_sale_in_the_last_year_is_refused(monkeypatch):
    doc = sell_the_home(household(loans=[home_loan()]))
    last_year = SELL - START + 1
    assert run(doc, years=last_year)[SELL].mortgage_balance == 0
    monkeypatch.setitem(rule_registry.RULES, 'principal_disposition',
                        lambda ws, ctx: False)
    with pytest.raises(InvariantBreachedError, match='its mortgage was not repaid'):
        run(doc, years=last_year)
