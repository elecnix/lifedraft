"""The ranked table shows the best plans of every job choice.

With every withdrawal order tried on every strategy
(https://github.com/elecnix/lifedraft/issues/679), the plans of the best-paid
job choice can fill the first 15 rows on their own. The text, HTML and Markdown
reports must still show the other job choices.

Fabricated round numbers only (DP#4, DP#15).
"""
import re

import pytest

from output_plugins import HtmlReport, MarkdownReport, TextReport

CFG = {
    'family': {'members': [{'role': 'primary', 'gross_income': 160_000},
                           {'role': 'spouse', 'gross_income': 75_000}]},
    'property': {'house_value': 1_000_000, 'mortgage_balance': 400_000, 'ltv_max': 0.80},
    'accounts': {'resp_current_balance': 120_000},
    'assumptions': {'investment_return': 0.07, 'resp_eap_taxable_portion': 0.60,
                    'resp_eap_tax_rate': 0.15},
}


def _plan(name, net_benefit, job=None):
    row = {
        'strategy': name, 'net_benefit': net_benefit, 'objective_score': net_benefit,
        'future_value': net_benefit + 500_000,
        'total_debt': 500_000, 'cash_out': 0, 'ltv': 0.40,
        'readvanceable_mortgage': False, 'deduct_later': False, 'resp_cash_out': 0,
    }
    if job is not None:
        row.update(income_scenario_id=job, income_scenario_label=f'Job {job}')
    return row


def _plans(job, best, count=20):
    return [_plan(f'plan-{job}-{i}', best - 1_000 * i, job) for i in range(count)]


def _table(report):
    """The ranked table as (title, [(rank, row text), ...])."""
    out = report.render()
    if isinstance(report, HtmlReport):
        card = next(c for c in out.split('<h2>') if c.startswith('📈'))
        body = card.split('<tbody>')[1].split('</tbody>')[0]
        rows = [re.sub(r'<[^>]+>', ' ', line) for line in body.split('</tr>') if 'plan-' in line]
        title = card.split('</h2>')[0]
    elif isinstance(report, MarkdownReport):
        section = next(x for x in out.split('\n## ') if x.split('\n')[0].startswith(('Top', '5 Best')))
        rows = [line.strip('| ') for line in section.split('\n') if 'plan-' in line]
        title = section.split('\n')[0]
    else:
        section = out.split('📈')[1].split('📅')[0]
        rows = [line for line in section.split('\n') if 'plan-' in line]
        title = section.split('\n')[0]
    return title.strip('📈 :'), [(int(row.split()[0]), row) for row in rows]


@pytest.fixture(params=[TextReport, HtmlReport, MarkdownReport])
def table(request):
    return lambda results: _table(request.param(results, CFG, title='Report'))


def test_a_job_choice_ranked_below_row_15_is_still_shown(table):
    title, rows = table(_plans('better', 900_000) + _plans('worse', 500_000))
    assert title.lower() == '5 best plans for each job choice'
    # Overall ranks, in the overall order: the gap shows what was left out.
    assert [rank for rank, _ in rows] == [1, 2, 3, 4, 5, 21, 22, 23, 24, 25]
    for rank, row in rows:
        job, i = ('better', rank - 1) if rank <= 20 else ('worse', rank - 21)
        assert f'Job {job}' in row and f'plan-{job}-{i}' in row


def test_the_rows_stay_in_the_overall_order_when_job_choices_alternate(table):
    mixed = [plan for pair in zip(_plans('better', 900_000), _plans('worse', 899_500))
             for plan in pair]
    _, rows = table(mixed)
    assert [rank for rank, _ in rows] == list(range(1, 11))
    assert ['better' in row for _, row in rows] == [True, False] * 5


@pytest.mark.parametrize('job', [None, 'only'])
def test_one_job_choice_keeps_the_first_15_rows(table, job):
    title, rows = table(_plans(job, 900_000))
    assert title.lower() == 'top 15 scenarios'
    assert [rank for rank, _ in rows] == list(range(1, 16))
    assert not any('Job ' in row for _, row in rows)
