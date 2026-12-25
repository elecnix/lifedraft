"""Issue #622: a taxable account that lists no holdings is taxed on the declared default yield.

Every case runs a household document through ``FamilySimulation``. The document is the shipped
two-adult example, with no savings, a 6% return and 100,000 in taxable accounts, at cost.
"""

import copy
import json
import os

import pytest

import contract_schema
import input_contract
import model_fidelity
from countries.canada.adapter import CanadaAdapter
from countries.canada.portfolio import PortfolioConfig
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'examples', 'lifedraft', 'minimal-two-adult', 'input.json')
FUNDS = [{'holdings': [{'product': name, 'weight': 1.0}]}
         for name in ('synthetic_global_equity_index', 'synthetic_balanced_index')]
BOTH_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def document(default_yield, time_step, *accounts):
    """``accounts`` replace the example's taxable account: (balance, fields to change)."""
    with open(EXAMPLE, encoding='utf-8') as f:
        doc = json.load(f)
    template = next(a for a in doc['accounts'] if a['kind'] == 'non_reg')
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'non_reg']
    for number, (balance, fields) in enumerate(accounts):
        account = {**copy.deepcopy(template), 'id': f'taxable_{number}', 'acb': balance, **fields}
        account['balance'] = {**template['balance'], 'amount': balance}
        doc['accounts'].append(account)
    doc['assumptions'].update(savings_rate=0.0, default_non_reg_yield=default_yield,
                              time_step=time_step)
    return doc


def first_year(doc, change=None):
    contract_schema.validate_contract(doc)
    mapped = input_contract.to_internal_config(doc)
    if change is not None:
        change(mapped['portfolio']['accounts']['non_reg'])
    cfg = SimulationConfig.from_dict(mapped)
    cfg.projection_years = 1
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()[0]


def after_tax(year, taxed_income):
    """100,000 that earns 6% in the year, and pays tax on ``taxed_income`` at the full rate."""
    return pytest.approx(106_000 - taxed_income * year.primary_marginal, abs=0.01)


@BOTH_STEPS
@pytest.mark.parametrize('default_yield, taxed_income', [(0.0, 0), (0.03, 3_000), (None, 2_000)])
def test_an_empty_list_of_holdings_uses_the_default(default_yield, taxed_income, time_step):
    year = first_year(document(default_yield, time_step, (100_000, {'holdings': []})))
    assert year.primary_marginal > 0.3
    assert year.non_reg_balance == after_tax(year, taxed_income)


@BOTH_STEPS
@pytest.mark.parametrize('declared, taxed_income', [
    (None, 3_000), ({'interest': 0.0}, 0), ({'interest': 0.05}, 5_000)])
def test_a_declared_yield_wins_over_the_default_even_at_zero(declared, taxed_income, time_step):
    def change(account):
        del account['holdings']
        if declared is not None:
            account['yield'] = declared
    year = first_year(document(0.03, time_step, (100_000, {'holdings': []})), change)
    assert year.non_reg_balance == after_tax(year, taxed_income)


@BOTH_STEPS
def test_holdings_win_over_the_default(time_step):
    with_low, with_high = (first_year(document(default, time_step, (100_000, {})))
                           for default in (0.0, 0.05))
    assert with_low.non_reg_balance == with_high.non_reg_balance


@BOTH_STEPS
def test_savings_of_a_household_with_no_taxable_account_use_the_default(time_step):
    balances = []
    for default_yield in (0.0, 0.05):
        doc = document(default_yield, time_step)
        doc['assumptions']['savings_rate'] = 0.5
        balances.append(first_year(doc).non_reg_balance)
    assert balances[0] > balances[1] > 0


@BOTH_STEPS
def test_each_account_counts_for_its_own_share(time_step):
    """Half the money lists its holdings and half lists none."""
    listed, unlisted, mixed = (
        first_year(document(0.03, time_step, *accounts)).non_reg_balance
        for accounts in ([(100_000, {})], [(100_000, {'holdings': []})],
                         [(50_000, {}), (50_000, {'holdings': []})]))
    assert listed != unlisted
    assert mixed == pytest.approx((listed + unlisted) / 2, abs=0.01)


@BOTH_STEPS
def test_the_same_holdings_in_two_accounts_are_taxed_once(time_step):
    one, two = (first_year(document(0.03, time_step, *accounts)).non_reg_balance
                for accounts in ([(100_000, {})], [(50_000, {}), (50_000, {})]))
    assert two == pytest.approx(one, abs=0.01)


@BOTH_STEPS
def test_two_accounts_of_different_sizes_count_by_their_balance(time_step):
    """One account of 75,000 and one of 25,000, each in its own fund."""
    first, second = FUNDS
    all_first, all_second, both = (
        first_year(document(0.03, time_step, *accounts)).non_reg_balance
        for accounts in ([(100_000, first)], [(100_000, second)], [(75_000, first), (25_000, second)]))
    assert all_first != all_second
    assert both == pytest.approx(0.75 * all_first + 0.25 * all_second, abs=0.01)


@BOTH_STEPS
def test_an_account_that_opens_at_zero_changes_nothing(time_step):
    first, second = FUNDS
    alone, beside = (first_year(document(0.03, time_step, *accounts)).non_reg_balance
                     for accounts in ([(100_000, first)], [(100_000, first), (0, second)]))
    assert beside == pytest.approx(alone, abs=0.01)


@BOTH_STEPS
def test_cash_beside_holdings_does_not_dilute_them(time_step):
    cash = {'holdings': [], 'nature': 'cash', 'interest_rate': 0.04}
    invested, in_cash, both = (
        first_year(document(0.03, time_step, *accounts)).non_reg_balance
        for accounts in ([(100_000, {})], [(100_000, cash)], [(50_000, {}), (50_000, cash)]))
    assert both == pytest.approx((invested + in_cash) / 2, abs=0.01)


@BOTH_STEPS
def test_a_cash_account_keeps_its_own_interest(time_step):
    cash = {'holdings': [], 'nature': 'cash', 'interest_rate': 0.04}
    low, high = (first_year(document(default, time_step, (100_000, cash))) for default in (0.0, 0.05))
    assert low.non_reg_balance == high.non_reg_balance
    assert low.non_reg_balance == pytest.approx(104_000 - 4_000 * low.primary_marginal, abs=0.01)


CASH = {'holdings': [], 'nature': 'cash', 'interest_rate': 0.04}


@pytest.mark.parametrize('default_yield, accounts, says', [
    (0.03, [(75_000, {}), (25_000, {'holdings': []})],
     ["25% of the money in taxable accounts lists no holdings", "3.00% a year, taxed as interest",
      "the household's own figure"]),
    (None, [(100_000, {'holdings': []})], ["100% of the money", "2.00% a year", "the program's own figure"]),
    (0.0, [(100_000, {'holdings': []})], ["100% of the money", "0.00% a year", "the household's own figure"]),
    (None, [], ["no taxable account holds investments yet", "2.00% a year", "the program's own figure"]),
    (None, [(100_000, CASH)], ["no taxable account holds investments yet"]),
    (None, [(100_000, {})], None),
    (None, [(50_000, {}), (50_000, CASH)], None),
])
def test_the_report_says_where_the_default_applies(default_yield, accounts, says):
    mapped = input_contract.to_internal_config(document(default_yield, 'yearly', *accounts))
    report = '\n'.join(model_fidelity.render_text(mapped))
    assert ('flat default yield' in report) == (says is not None)
    for words in says or []:
        assert words in report


def test_a_portfolio_written_and_read_back_keeps_what_nobody_declared():
    accounts = {'non_reg': {'balance': 100_000}, 'tfsa': {'yield': {'interest': 0.0}}}
    portfolio = PortfolioConfig.from_dict({'accounts': accounts})
    again = PortfolioConfig.from_dict(portfolio.to_dict())
    for read in (portfolio, again):
        assert read.accounts['non_reg'].undeclared_yield_share == 1.0
        assert read.accounts['tfsa'].undeclared_yield_share == 0.0
