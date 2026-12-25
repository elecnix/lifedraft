"""One price for a sale in retirement: the year's tax with the sale, less the tax without it."""
import ast
from dataclasses import replace
from pathlib import Path

import pytest

from canada_state_accessors import GIS_COUNTABLE_INCOME_KEY
from countries.canada.retirement_transition import plan_drawdown_net
from countries.canada.withdrawal_tax import BracketTax, Income, Tax, added_tax, smallest_sale
from rule_registry import RULES
from simulation_state import SimState, _build_year_inputs, simulate_year_pure
from tax_calculator import tax_on_income
from tax_data import default_tax_provider
from test_issue_679_solvency import _base_config
from test_issue_691_emergency_sale_tax import first_year, retired

ROOT = Path(__file__).resolve().parent.parent
YEAR = 2030


def tax_with_bends(bends):
    """A tax on a total, from ``[(up to, rate), ...]``. A negative rate is a tax that falls."""
    def tax(total):
        owed, start = 0.0, 0.0
        for end, rate in bends:
            owed += max(0.0, min(total, end) - start) * rate
            start = end
        return owed
    return tax


END = float('inf')
UP_AND_DOWN = [(2_000, .10), (5_000, .70), (9_000, .20), (12_000, .90), (END, .15)]
OVER_100_PERCENT = [(3_000, .20), (4_000, 1.60), (END, .30)]
FALLS = [(3_000, .40), (4_000, -.30), (END, .40)]


def by_the_cent(need, cash, capacity):
    """The first amount that is enough, tried cent by cent."""
    return next((c / 100 for c in range(round(capacity * 100) + 1) if cash(c / 100) >= need - 1e-9), None)


@pytest.mark.parametrize('bends, most', [(UP_AND_DOWN, 1.0), (OVER_100_PERCENT, 1.0), (FALLS, 1.3)],
                         ids=['up and down', 'over 100%', 'falls'])
@pytest.mark.parametrize('need', [500, 2_390, 2_400, 2_401, 3_000, 5_990, 7_500])
def test_the_search_finds_the_first_amount_that_is_enough(bends, most, need):
    tax = tax_with_bends(bends)

    def cash(sold):
        return sold - tax(sold)

    expected = by_the_cent(need, cash, 20_000)
    sold, enough = smallest_sale(need, 20_000, cash, most, YEAR)
    assert enough == (expected is not None)
    assert expected - 0.01 - 1e-6 <= sold <= expected + 1e-6


def test_when_nothing_is_enough_everything_is_sold():
    tax = tax_with_bends(UP_AND_DOWN)
    assert smallest_sale(9_000, 10_000, lambda x: x - tax(x), 1.0, YEAR) == (10_000, False)


def test_a_search_that_does_not_settle_stops_with_an_error():
    """From 3,000 to 4,000 the tax takes every dollar, so the last 5 cents need 20,000 steps.
    The answer is just over 4,000. An error is right, and the last guess would not be."""
    tax = tax_with_bends([(3_000, .20), (4_000, 1.0), (END, .20)])
    with pytest.raises(RuntimeError, match=r'In 2030, no sale was found that leaves 2,400\.05'):
        smallest_sale(2_400.05, 20_000, lambda x: x - tax(x), 1.0, YEAR)


def test_a_very_large_sale_is_not_refused_for_its_rounding():
    """Up to a billion, where a float can't hold a hundred-millionth of a dollar."""
    tax = tax_with_bends([(300_000_000, .5331), (END, 0.0)])
    for step in range(1, 41):
        need = step * 20_123_456.789
        sold, enough = smallest_sale(need, 1_000_000_000, lambda x: x - tax(x), 1.0, YEAR)
        assert enough and sold - tax(sold) == pytest.approx(need, abs=1e-5)


def test_a_tax_that_falls_more_than_it_says_is_refused():
    tax = tax_with_bends(FALLS)
    with pytest.raises(ValueError, match=r'In 2030, selling .* more left .* more in cash'):
        smallest_sale(2_500, 20_000, lambda x: x - tax(x), 1.0, YEAR)


BRACKETS = [{'min': 0, 'max': 50_000, 'rate': .30}, {'min': 50_000, 'max': None, 'rate': .50}]


def test_todays_tax_is_a_total_for_each_adult():
    """60,000 besides OAS: 15,000 + 5,000. With 9,000 of OAS, 69,000 is 4,000 over 65,000."""
    tax = BracketTax(YEAR, BRACKETS, oas_threshold=65_000)(
        {'primary': Income(qpp_cpp=10_000, employer_pension=20_000, rrsp=30_000, oas=9_000),
         'spouse': Income(pay=40_000)})
    assert (tax['primary'].income_tax, tax['primary'].oas_given_back) == pytest.approx((20_000, 600))
    assert (tax['spouse'].income_tax, tax['spouse'].oas_given_back) == pytest.approx((12_000, 0))


def test_interest_protects_oas_and_an_old_loss_does_not():
    tax = BracketTax(YEAR, BRACKETS, oas_threshold=65_000)
    income = Income(rrsp=60_000, oas=9_000)
    interest = tax({'a': income.plus('interest_paid', 4_000)})['a']
    loss = tax({'a': income.plus('losses_carried_forward', 4_000)})['a']
    assert (interest.income_tax, interest.oas_given_back) == pytest.approx((18_000, 0))
    assert (loss.income_tax, loss.oas_given_back) == pytest.approx((18_000, 600))


# --- the planner, with an invented tax for two adults ---


class BentTax:
    """Each adult pays a tax with bends on all their income."""
    year, most_cash_per_dollar = YEAR, 1.0

    def __init__(self, **bends):
        self.taxes = {who: tax_with_bends(b) for who, b in bends.items()}

    def __call__(self, incomes):
        return {who: Tax(self.taxes[who](income.besides_oas)) for who, income in incomes.items()}


FIRST = [(200, .10), (500, .70), (900, .20), (END, .15)]
SECOND = [(300, .20), (400, 1.60), (END, .30)]
OWNED = {'tfsa_primary_balance': 150.0, 'rrsp_balance': 600.0, 'spouse_rrsp_balance': 700.0}


@pytest.mark.parametrize('order', [['rrsp'], ['non_reg', 'rrsp', 'tfsa'], ['tfsa', 'rrsp', 'non_reg']], ids='-'.join)
@pytest.mark.parametrize('adults', [1, 2])
@pytest.mark.parametrize('need', [60, 430, 700])
def test_the_planner_sells_the_smallest_total_that_is_enough(order, adults, need):
    bends = dict(zip(['primary', 'spouse'][:adults], [FIRST, SECOND]))
    incomes = {who: Income(employer_pension=100) for who in bends}
    plan = plan_drawdown_net(need, order, OWNED, 400.0, 200.0, BentTax(**bends), incomes)

    # The same sale, written out: what each account gives, whose income it is, and how much of it.
    accounts = {'tfsa': [(150, 'primary', 0)], 'non_reg': [(400, 'primary', .25)],
                'rrsp': [(600, 'primary', 1), (700, 'spouse' if adults == 2 else 'primary', 1)]}
    taxes = {who: tax_with_bends(b) for who, b in bends.items()}

    def cash(total):
        left, income = total, dict.fromkeys(bends, 100.0)
        for token in order:
            for most, who, share in accounts[token]:
                sold = min(left, most)
                left -= sold
                income[who] += sold * share
        return total - sum(taxes[who](income[who]) - taxes[who](100.0) for who in bends)

    expected = by_the_cent(need, cash, sum(most for token in order for most, _, _ in accounts[token]))
    assert expected - 0.01 - 1e-6 <= plan.total_withdrawn <= expected + 1e-6
    assert plan.net_delivered == pytest.approx(need)
    assert sum(plan.tax_by_balance.values()) == pytest.approx(plan.total_withdrawn - need)


# --- one calculation of the OAS ---


def test_a_forced_minimum_and_a_withdrawal_take_back_the_same_oas():
    """The same 40,000 from a RRIF, on the same income, forced or chosen."""
    tax = BracketTax(YEAR, BRACKETS, oas_threshold=65_000)
    before = {'primary': Income(qpp_cpp=20_000, oas=9_000)}
    forced = added_tax(tax, before, {'primary': before['primary'].plus('rrif_or_lif', 40_000)})['primary']
    plan = plan_drawdown_net(1_000_000, ['rrsp'], {'rrsp_balance': 40_000.0}, 0.0, 0.0, tax, before)
    assert plan.oas_clawback == pytest.approx(forced.oas_given_back) == pytest.approx(600)
    assert plan.tax_by_balance['rrsp_balance'] == pytest.approx(forced.income_tax)


def test_the_oas_formula_is_written_once():
    """A second copy could give another amount for the same income, as it did before."""
    def takes_back(node):
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)):
            return False
        names = {getattr(side, 'id', getattr(side, 'attr', '')).lower() for side in (node.left, node.right)}
        fixed = {getattr(side, 'value', None) for side in (node.left, node.right)}
        around = ast.unparse(node).lower()
        return (any('recovery_rate' in name or 'clawback_rate' in name for name in names)
                or (0.15 in fixed and ('threshold' in around or 'oas' in around)))

    found = []
    for path in sorted((ROOT / 'countries' / 'canada').rglob('*.py')) + sorted(ROOT.glob('rules_*.py')):
        if 'tests' in path.parts:
            continue
        for function in ast.walk(ast.parse(path.read_text())):
            if isinstance(function, ast.FunctionDef):
                names = {a.arg for a in function.args.args}
                found += [f'{path.name}:{function.name}' for node in ast.walk(function)
                          if takes_back(node) or (
                              isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)
                              and 'rate' in names and 'threshold' in names
                              and getattr(node.right, 'id', '') == 'rate')]
    assert found == ['retirement.py:oas_given_back']


# --- in the engine ---


def spouse_of_75(pension):
    return {**retired('spouse', pension, rrsp_balance=500_000), 'birth_year': 1951}


def test_each_sale_reaches_the_tax_as_the_right_kind_of_income(monkeypatch):
    """The second adult is 75: RRSP money is RRIF income, whichever way it comes out. The first is 67."""
    asked = []
    real = BracketTax.__call__

    def listen(self, incomes):
        asked.append(incomes)
        return real(self, incomes)
    monkeypatch.setattr(BracketTax, '__call__', listen)
    members = [retired('primary', 10_000, rrsp_balance=20_000), spouse_of_75(30_000)]
    year = first_year('yearly', members, pot=(10_000, 6_000), order=('rrsp',), spending=150_000, expense=60_000)
    # The emergency sells the investments first, then the RRIF.
    assert [event['source'] for event in year.forced_liquidation_events] == ['non_reg', 'registered']

    first, second = asked[-1]['primary'], asked[-1]['spouse']
    assert (first.qpp_cpp, first.employer_pension) == pytest.approx((6_000, 10_000))
    assert (second.qpp_cpp, second.employer_pension) == pytest.approx((6_000, 30_000))
    assert first.rrsp == pytest.approx(20_000)
    assert first.rrif_or_lif == second.rrsp == 0
    assert second.rrif_or_lif == pytest.approx(500_000 - year.spouse_rrsp)
    assert first.taxable_gains == pytest.approx(2_000)
    assert second.taxable_gains == first.other == second.other == first.pay == second.pay == 0


@pytest.mark.parametrize('accounts, order, kinds', [
    ({'lif_balance': 5_000}, 'lif', {'rrif_or_lif': 5_000}),
    ({'lira_balance': 5_000}, 'lira', {'rrif_or_lif': 5_000}),
    ({'fhsa_balance': 5_000}, 'fhsa', {'other': 5_000}),
    ({'spouse_rrsp_balance': 5_000}, 'rrsp', {'rrif_or_lif': 5_000}),
    ({'rrsp_balance': 5_000}, 'rrsp', {'rrsp': 5_000}),
])
def test_each_account_makes_its_own_kind_of_income(accounts, order, kinds):
    """The first adult is taxed on everything. The second one's RRSP is a RRIF all the same."""
    plan = plan_drawdown_net(100_000, [order], accounts, 0, 0, BracketTax(YEAR, BRACKETS), {'primary': Income()},
                             fhsa_taxable=True, rrif_owners=frozenset({'spouse'}))
    assert plan.income_added == {'primary': Income(**kinds)}


def test_a_sale_of_everything_leaves_nothing_behind():
    """These two balances don't add up exactly, so the second account kept a trace of its money."""
    accounts = {'tfsa_primary_balance': 523_456.78 * 1.06, 'rrsp_balance': 20_123.45 * 1.06}
    plan = plan_drawdown_net(9_000_000, ['tfsa', 'rrsp'], accounts, 0, 0, BracketTax(YEAR, BRACKETS),
                             {'primary': Income()})
    assert {key: balance + plan.balance_deltas[key] for key, balance in accounts.items()} == dict.fromkeys(accounts, 0.0)


def test_a_direct_callers_other_income_still_counts():
    """60,000 from investments that cost nothing, on top of nothing and of 50,000. Half is taxed."""
    table = default_tax_provider().get_combined_brackets(2026, 'quebec')

    def sold(other):
        state = SimState(mortgage_balance=0, non_reg_balance=500_000, non_reg_acb=0,
                         emergency_reserve_balance=0, jurisdiction_state={'canada': {GIS_COUNTABLE_INCOME_KEY: None}})
        year, _ = simulate_year_pure(state=state, year=0, inputs=_build_year_inputs(
            allocations={'_primary_income': 0, '_annual_savings': 0}, config=_base_config(), investment_return=0.0,
            primary_marginal_rate=0.0, year_brackets=table, after_tax_income=0.0, drawdown_order=['non_reg'],
            drawdown_net_target=60_000, drawdown_other_taxable_income=other))
        return year.drawdown_income

    for other in (0, 50_000):
        gross = sold(other)
        assert gross - tax_on_income(other + gross / 2, table) + tax_on_income(other, table) == pytest.approx(60_000)
    assert sold(50_000) > sold(0)


@pytest.mark.parametrize('rule', ['retirement_drawdown', 'rrif_minimum'])
def test_a_withdrawal_without_a_tax_table_is_refused(monkeypatch, rule):
    real = RULES[rule]
    monkeypatch.setitem(RULES, rule, lambda ws, ctx: real(ws, replace(ctx, year_brackets=None)))
    with pytest.raises(ValueError, match='no tax brackets for 2026: a withdrawal cannot be taxed'):
        first_year('yearly', [retired('primary', 10_000), spouse_of_75(30_000)], order=('rrsp',), spending=150_000)
