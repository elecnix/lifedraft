"""Issue #720: a household isn't out of money while a LIF or an FHSA can pay.

The yearly cash check looked at non-registered savings, TFSAs and RRSPs only.
Every test runs the engine.
"""

import contextlib
import io

import pytest

from countries.canada.locked_in_account import lif_maximum_withdrawal
from countries.canada.rate_model import RatePath, RateStep
from countries.canada.strategies import STRATEGY_BALANCED
from liquidation_waterfall import summarize_solvency
from optimize import evaluate_strategy_with_simulation
from output_plugins import HtmlReport, MarkdownReport, _print_runway_report
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START = 2026
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _run(*, time_step='yearly', years=4, members, living_costs, tfsa=0.0,
         lif=0.0, jurisdiction='quebec', order=None, mortgage=0.0,
         first_home=None):
    members = [dict(m) for m in members]
    members[0]['tfsa_balance'] = tfsa
    retirement = {'spending_target': living_costs}
    if order:
        retirement['drawdown_order'] = order
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0,
        house_value=500_000, mortgage_balance=mortgage, mortgage_rate=0.05,
        amortization_years=25, margin_available=0, children=[],
        living_costs=living_costs, time_step=time_step, savings_rate=0.0,
        lira_data={'balance': lif, 'birth_year': 1950, 'conversion_year': 2025,
                   'jurisdiction': jurisdiction, 'reference_rate': 0.06},
        first_home_purchases=first_home or [],
        family_members=members,
        portfolio_data={'non_registered_balance': 0.0},
        retirement_data=retirement)
    return FamilySimulation(cfg).run()


RETIRED = [{'role': 'primary', 'id': 'primary', 'gross_income': 0,
            'birth_year': 1950, 'retirement_age': 65,
            'cpp_monthly_estimated': 0}]


def _worker(role='primary', fhsa=0.0, income=60_000, birth_year=1990):
    return {'role': role, 'id': role, 'gross_income': income,
            'birth_year': birth_year, 'retirement_age': 65,
            'fhsa_balance': fhsa, 'fhsa_room_accumulated': 0,
            'cpp_monthly_estimated': 0}


def _sold(result, source):
    return sum(e['gross_drawn'] for e in result.forced_liquidation_events
               if e['source'] == source)


def _paid_in_full(result):
    return (not result.ruined
            and result.solvency_covered == pytest.approx(result.solvency_shortfall))


@TIME_STEPS
def test_a_lif_pays_what_is_missing(time_step):
    results = _run(time_step=time_step, members=RETIRED, living_costs=40_000,
                   lif=600_000)
    left = 600_000.0
    for r in results:
        assert r.solvency_shortfall > 0
        assert _paid_in_full(r), r.year
        # Taxed as income, so more leaves the account than the bills need.
        assert _sold(r, 'lif') > r.solvency_shortfall
        left -= r.lif_withdrawal + _sold(r, 'lif')
        assert r.lif_balance == pytest.approx(left, abs=0.01)


@TIME_STEPS
@pytest.mark.parametrize('order', [None, ['tfsa', 'non_reg', 'rrsp', 'lif']])
def test_a_lif_never_gives_more_than_its_yearly_maximum(time_step, order):
    """A federal LIF. With ``order``, the retirement withdrawal takes some first."""
    results = _run(time_step=time_step, members=RETIRED, living_costs=60_000,
                   lif=300_000, jurisdiction='federal', order=order)
    opening = 300_000.0
    for r in results:
        year = START + r.year - 1
        # The published factors go by the age at the start of the year.
        ceiling = lif_maximum_withdrawal(opening, year - 1950 - 1, year,
                                         jurisdiction='federal')
        assert 0 < ceiling < opening
        assert opening - r.lif_balance == pytest.approx(ceiling, abs=0.01), year
        assert r.ruined, year
        opening = r.lif_balance


@TIME_STEPS
def test_an_fhsa_pays_what_is_missing(time_step):
    results = _run(time_step=time_step, members=[_worker(fhsa=40_000)],
                   living_costs=50_000)
    before = 40_000.0
    for r in results:
        assert r.solvency_shortfall > 0
        assert _paid_in_full(r), r.year
        assert _sold(r, 'fhsa') > r.solvency_shortfall
        assert before - r.total_assets == pytest.approx(_sold(r, 'fhsa'), abs=0.01)
        before = r.total_assets


def test_the_second_owners_fhsa_pays_too():
    """The first owner's 1,000 is not enough, so the second owner's pays the rest."""
    members = [_worker(fhsa=1_000), _worker('spouse', fhsa=30_000, income=0)]
    first = _run(members=members, living_costs=50_000)[0]
    assert _paid_in_full(first)
    assert _sold(first, 'fhsa') > 1_000
    assert first.total_assets == pytest.approx(31_000 - _sold(first, 'fhsa'), abs=0.01)


def test_other_savings_go_first():
    retired = _run(members=RETIRED, living_costs=40_000, lif=600_000,
                   tfsa=500_000, order=['non_reg'])
    worker = _run(members=[_worker(fhsa=40_000)], living_costs=50_000, tfsa=30_000)
    for r in retired + worker:
        assert _sold(r, 'tfsa') > 0
        assert _sold(r, 'lif') == _sold(r, 'fhsa') == 0
        assert _paid_in_full(r)


def test_an_fhsa_is_not_taxed_in_the_year_it_buys_a_first_home():
    """The tax-free withdrawal comes after the check (#711), so the check leaves
    the account alone that year."""
    results = _run(members=[_worker(fhsa=40_000)], living_costs=50_000,
                   first_home=[{'buyer': 'primary', 'year': START + 1}])
    assert _sold(results[0], 'fhsa') > 0
    assert _sold(results[1], 'fhsa') == 0
    assert results[1].non_reg_balance == pytest.approx(
        40_000 - _sold(results[0], 'fhsa'), abs=0.01)


def test_an_fhsa_that_only_the_spouse_has_pays_too():
    primary = {k: v for k, v in _worker().items() if not k.startswith('fhsa')}
    first = _run(members=[primary, _worker('spouse', fhsa=30_000, income=0)],
                 living_costs=50_000)[0]
    assert _paid_in_full(first)
    assert first.total_assets == pytest.approx(30_000 - _sold(first, 'fhsa'), abs=0.01)


@pytest.mark.parametrize('buyer, cashed', [('primary', 30_000), ('spouse', 20_000)])
def test_only_the_buyers_fhsa_is_left_alone(buyer, cashed):
    """The bills need more than either FHSA holds, so the other one is emptied."""
    members = [_worker(fhsa=20_000), _worker('spouse', fhsa=30_000, income=0)]
    first = _run(members=members, living_costs=90_000, years=1,
                 first_home=[{'buyer': buyer, 'year': START}])[0]
    assert _sold(first, 'fhsa') == pytest.approx(cashed)
    assert first.ruined


def test_the_report_names_what_was_cashed(capsys):
    from output_plugins import _print_solvency_report
    results = _run(members=[_worker(fhsa=5_000)], living_costs=50_000)
    solvency = summarize_solvency(results)
    assert solvency['forced_liquidation_gross_by_source']['fhsa'] == pytest.approx(5_000)
    _print_solvency_report([{'label': 'plan', 'solvency': solvency}])
    assert 'FHSA (fully taxable)' in capsys.readouterr().out


def _job_loss_reports(savings, living_costs=30_000, **extra):
    """What the three reports say about a job lost in the second year, when the
    household has only these savings."""
    member = {'role': 'primary', 'gross_income': 80_000, 'birth_year': 1990,
              'retirement_age': 65, 'cpp_monthly_estimated': 0,
              'income_segments': [{'kind': 'ei', 'amount': 20_000,
                                   'from': '2027-01-01', 'to': None}], **savings}
    config = {
        'assumptions': {'start_year': START, 'projection_years': 3,
                        'investment_return': 0.0, 'capital_gains_inclusion': 0.5,
                        'inflation': 0.0},
        'family': {'members': [member]},
        'property': {'house_value': 500_000, 'mortgage_balance': 0,
                     'mortgage_rate': 0.05, 'ltv_max': 0.0},
        'household_budget': {'living_costs': living_costs}, **extra}
    rows = [{**evaluate_strategy_with_simulation(
        'balanced', STRATEGY_BALANCED, SimulationConfig.from_dict(config),
        RatePath('flat', [RateStep(0.05, 0, 60)], 'fixed')),
        'label': 'Job loss', 'income_scenario_id': 'jobloss',
        'income_scenario_label': 'Job loss', 'ltv': 0.0, 'cash_out': 0.0}]
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        _print_runway_report(rows)
    return (console.getvalue(), HtmlReport(rows, config, 'inline').render(),
            MarkdownReport(rows, config, 'inline').render())


@pytest.mark.parametrize('savings, account', [
    ({'fhsa_balance': 40_000}, 'FHSA'), ({'rrsp_balance': 60_000}, 'RRSP'),
    ({'rrsp_balance': 10_000, 'fhsa_balance': 40_000}, 'RRSP and FHSA'),
])
def test_the_job_loss_table_names_the_taxed_account_that_paid(savings, account):
    console, page, markdown = _job_loss_reports(savings)
    assert '(survives working life)' in console.split('Job loss')[1]
    assert f'drew {account} (taxed at low yr-rate)' in console
    for report in (page, markdown):
        assert f'drew {account} — taxed at the low job-loss-year rate' in report


def _job_lost_at_61_with_a_lif(living_costs):
    return _job_loss_reports({'birth_year': 1965, 'retirement_age': 70}, living_costs, lira={
        'balance': 400_000, 'birth_year': 1965, 'conversion_year': 2025,
        'jurisdiction': 'quebec', 'reference_rate': 0.06})


def test_the_job_loss_table_doesnt_name_a_lif_that_gave_only_its_minimum():
    """20,000 of EI and a minimum of 13,800 leave 30,189.04 once taxed (#325). That pays
    30,000 of living costs, so nothing more leaves the LIF."""
    for report in _job_lost_at_61_with_a_lif(30_000):
        assert 'survives working life' in report
        assert 'drew LIF' not in report


def test_the_job_loss_table_names_a_lif_that_paid():
    """An adult of 61 who still works already has a LIF."""
    reports = _job_lost_at_61_with_a_lif(35_000)
    assert 'drew LIF (taxed at low yr-rate)' in reports[0]
    assert all('drew LIF — taxed' in report for report in reports[1:])
