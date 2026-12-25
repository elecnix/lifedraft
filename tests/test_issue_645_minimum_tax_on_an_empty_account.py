"""Issue #645: minimum tax must not erase an account that is below zero.

A sale that costs more than it brings left the non-registered account below
zero. When minimum tax was due that year, paying it set the account back to 0,
and net worth went up by the missing money. What is missing is now a bill, and
what the savings can't pay of it is reported.
"""

from types import SimpleNamespace

import pytest

from calculator_household import (
    SELL, both, config, household, money, net_worth, run, sell_the_home,
)
from rule_registry import YearWorkingState
from rules_amt import apply_amt

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def with_large_gains(doc, savings):
    """Investments that cost almost nothing, sold every year to pay the bills."""
    for account in doc['accounts']:
        account['balance'] = money(savings if account['kind'] == 'non_reg' else 0)
        if account['kind'] == 'non_reg':
            account['acb'] = 1_000
    return doc


def a_sold_home(selling_costs):
    """A home worth 10,000,000 that secures a line of 6,000,000 at 8%.

    Investments are sold to pay the interest before the home is sold.
    """
    doc = with_large_gains(sell_the_home(household()), 8_000_000)
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home.update(value=money(10_000_000), acb=10_000_000)
    home['sale']['selling_costs'] = selling_costs
    doc['liabilities'] = [{
        'id': 'home_line', 'owner': both(), 'kind': 'heloc',
        'balance': money(6_000_000), 'rate': 0.08, 'rate_type': 'variable',
        'limit': 6_400_000, 'collateral': 'principal_residence',
        'readvanceable': False, 'capitalize_interest': False,
        'deductibility': {'investment_portion': 0.0, 'personal_portion': 1.0}}]
    return doc


@TIME_STEPS
def test_500_000_more_of_costs_leaves_500_000_more_unpaid(time_step):
    first, second = (run(a_sold_home(costs), time_step=time_step)[SELL]
                     for costs in (12_000_000, 12_500_000))
    assert first.amt_net_charge > 0
    unpaid = [sold.solvency_shortfall - sold.solvency_covered for sold in (first, second)]
    assert unpaid[1] - unpaid[0] == pytest.approx(500_000, abs=0.01)
    assert net_worth(first) == net_worth(second) == 0
    for sold in (first, second):
        assert sold.amt_unfunded == pytest.approx(sold.amt_net_charge, abs=0.01)


def settle(balance, cost=0.0):
    """The rule alone, in a year with a gain of 1,000,000 and little income."""
    ws = YearWorkingState(new_nonreg_bal=balance, new_nonreg_acb=cost,
                          solvency_realized_gain=1_000_000)
    apply_amt(ws, SimpleNamespace(
        config=config(household()), calendar_year=SELL, primary_retired=True,
        spouse_retired=True, amt_credit_opening=(), qc_imr_credit_opening=()))
    assert ws.amt_net_charge > 20_000
    return ws


@pytest.mark.parametrize('balance, cost, cost_after', [
    (-50_000, -50_000, -50_000), (-50_000, 0.0, 0.0), (0.0, 0.0, 0.0)])
def test_an_account_with_nothing_in_it_pays_nothing(balance, cost, cost_after):
    ws = settle(balance, cost)
    assert (ws.new_nonreg_bal, ws.new_nonreg_acb) == (balance, cost_after)
    assert ws.amt_unfunded == ws.amt_net_charge


def test_an_account_smaller_than_the_tax_is_emptied():
    ws = settle(20_000, 5_000)
    assert (ws.new_nonreg_bal, ws.new_nonreg_acb) == (0, 0)
    assert ws.amt_unfunded == pytest.approx(ws.amt_net_charge - 20_000, abs=0.01)


def test_a_larger_account_pays_all_of_the_tax():
    ws = settle(1_000_000, 990_000)
    left = 1_000_000 - ws.amt_net_charge
    assert ws.new_nonreg_bal == ws.new_nonreg_acb == pytest.approx(left, abs=0.01)
    assert ws.amt_unfunded == 0
