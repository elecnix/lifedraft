"""Issue #805: the console report says what paid when planned withdrawals fell short.

Living on credit isn't the same news as living on savings, so "from its own
assets" may only appear when no other money was needed.
"""
import pytest

import output_plugins
from liquidation_waterfall import summarize_solvency
from output_plugins import HtmlReport, MarkdownReport, TextReport
from test_golden_trajectory_581 import golden_household_config
from test_issue_805_cash_check_decides import OTHER_MONEY, loan, rental, retiree

OWN = 'from its own assets'


def printed(capsys, *summaries):
    rows = [{'label': label, 'net_benefit': 0.0, 'drawdown_shortfall': summary, 'exhausted': summary['exhausted']}
            for label, summary in summaries]
    output_plugins._print_decumulation_shortfall_report(rows, {})
    return ' '.join(capsys.readouterr().out.split())


def summary(tfsa=15_000, money=None, **config):
    return retiree('yearly', tfsa, **(OTHER_MONEY[money] if money else {}), **config)[1]


def test_a_plan_that_needed_no_other_money_paid_from_its_own_assets(capsys):
    text = printed(capsys, ('Plan A', summary(tfsa=60_000)))
    assert OWN in text
    assert 'fell short' not in text


@pytest.mark.parametrize('money, paid', [
    ('a line of credit', 'line of credit $25,000'),
    ('the emergency reserve', 'emergency reserve $25,000'),
    ('a sale', 'non-registered investments $25,000 (a property sale added $200,000 to them)'),
])
def test_the_report_names_what_paid(capsys, money, paid):
    text = printed(capsys, ('Plan A', summary(money=money)))
    assert OWN not in text
    assert 'every scenario that drew down paid its retirement spending every year' in text
    assert ('Plan A, year 1: planned withdrawals fell short by $25,000, and other money paid '
            f'all of it. Money used that year: {paid}.') in text


def test_a_plan_that_still_runs_short_also_says_what_paid_the_rest(capsys):
    text = printed(capsys, ('Plan A', summary(properties=[rental(10_000)])))
    assert OWN not in text and 'No shortfall' not in text
    assert ('Plan A, year 1: planned withdrawals fell short by $25,000, and other money paid '
            '$10,000 of it.') in text


def test_later_years_and_other_plans_are_counted_not_dropped(capsys):
    # Four years at 40,000 on a TFSA of 15,000 and a line of 500,000.
    long = summary(years=4, credit_facility_limit=500_000, credit_facility_rate=0.0)
    assert len(long['paid_otherwise']) > 1, 'non-vacuity'
    more = len(long['paid_otherwise']) - 1
    text = printed(capsys, ('Plan A', long), ('Plan B', long), ('Plan C', summary(tfsa=60_000)))
    assert f'The same plan needed other money in {more} later year' in text
    assert text.count('Plan A, year 1:') == 1 and 'Plan B, year 1:' not in text
    assert 'Other money also paid part of the spending in 1 other scenario.' in text



@pytest.mark.parametrize('money', [None, 'a line of credit'])
def test_a_plan_that_was_not_checked_is_not_counted_as_paid(capsys, money):
    checked = summary(tfsa=15_000 if money else 60_000, money=money)
    not_checked = {**summary(tfsa=60_000), 'engaged': False}
    text = printed(capsys, ('Plan A', checked), ('Plan B', not_checked), ('Plan C', not_checked))
    assert 'every scenario' not in text
    assert 'No shortfall in 1 of 3 scenarios: each' in text
    assert '2 scenarios were not checked, which is not a finding of safety.' in text


def in_debt():
    """15,000 in a TFSA, 25,000 of investments that the withdrawal order leaves out, and
    40,000 of spending. A loan payment of 25,000 stays unpaid."""
    results, found = retiree(
        'yearly', 15_000, consumer_loans=[loan(25_000)],
        portfolio_data={'accounts': {'non_reg': {'balance': 25_000, 'cost_basis': 25_000}}},
        retirement_data={'spending_target': 40_000, 'oas_annual_max': 0.0, 'drawdown_order': ['tfsa']})
    solvency = summarize_solvency(results)
    assert solvency['uncovered_shortfall'] == pytest.approx(25_000) and not found['exhausted']
    return {'drawdown_shortfall': found, 'solvency': solvency, 'ruined': solvency['ruined']}


@pytest.mark.parametrize('others', [0, 1])
def test_a_plan_with_an_unpaid_bill_is_not_reassured(capsys, others):
    rows = [{'label': 'Plan A', 'net_benefit': 0.0, **in_debt()}] + [
        {'label': 'Plan B', 'net_benefit': 0.0, 'drawdown_shortfall': summary(tfsa=60_000), 'ruined': False}] * others
    output_plugins._print_decumulation_shortfall_report(rows, {})
    text = ' '.join(capsys.readouterr().out.split())
    assert 'every scenario' not in text
    assert ('No shortfall in 1 of 2 scenarios: each met' in text) is bool(others)
    assert ('No shortfall' in text) is bool(others)
    assert ('Plan A ran out of money for its bills in year 1, though no retirement spending is '
            'recorded as unpaid.') in text


@pytest.mark.parametrize('report', [TextReport, HtmlReport, MarkdownReport])
@pytest.mark.parametrize('money, marked', [('a line of credit', False), (None, True)])
def test_the_ranked_tables_mark_only_unpaid_spending(report, money, marked):
    """The same gap in the planned withdrawals, with and without a line that pays it."""
    found = summary(money=money)
    row = {'label': 'Plan A', 'strategy': 'a', 'net_benefit': 500_000, 'future_value': 500_000, 'total_debt': 0,
           'ltv': 0.0, 'objective_name': 'max_net_benefit', 'drawdown_shortfall': found,
           'exhausted': found['exhausted'], 'deduct_later': False, 'cash_out': 0, 'primary_income': None,
           'spouse_income': None, 'mortgage_rate': 0.05, 'readvanceable_mortgage': False}
    text = report([row], golden_household_config(), title='T').render()
    assert 'Plan A' in text
    assert ('EXHAUSTED yr 1' in text) is marked
