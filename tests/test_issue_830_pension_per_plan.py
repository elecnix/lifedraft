"""Issues #830 and #832: each compared plan gets the pension of its own career.

The estimate used to be made once, when the document was loaded. Every retirement age then
got the pension of the youngest one, and a raise or a layoff never changed it.
"""
import copy
import warnings
from datetime import date

import pytest

import input_contract
import model_fidelity
import simulation
from countries.canada.adapter import CanadaAdapter
from objective import objective_cfg
from optimize import _apply_income_scenario
from runway import shift_income_scenario_dates
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay, apply_overlay
from member_income import with_pension_estimates
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])


def work(amount=50_000, start='2005-01-01', end=None, kind='employment', **more):
    return {'id': 'work', 'kind': kind, 'amount': amount, 'from': start, 'to': end, **more}


def override(amount, start, end=None, kind='employment', **more):
    return {'income_id': 'work', 'kind': kind, 'amount': amount, 'from': start, 'to': end,
            **more}


def household(step='yearly', *, ages=(60,), income=None, history=None, scenario=None):
    """The example's couple on 2026-07-12. The first adult, born in December 1980, has
    earned 50,000 a year since 2005, with no raises. The second never worked."""
    doc = _two_generation_subset(_load_example())
    doc['assumptions'].update(time_step=step, salary_growth=0)
    doc['decisions']['income'] = [] if scenario is None else [
        {'id': 'changed', 'label': 'Changed', 'overrides': scenario}]
    first, second = (next(p for p in doc['people'] if p['id'] == i) for i in ('p1', 'p2'))
    first.update(birth_date='1980-12-15', incomes=[work() if income is None else income])
    if history is not None:
        first['earnings_history'] = history
    second['incomes'] = []
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = list(ages) if choice['person'] == 'p1' else [60]
    cfg = input_contract.to_internal_config(doc)
    if scenario is not None:
        cfg = _apply_income_scenario(cfg, discover_anchors(cfg)['income'][0])
    return cfg


def run(cfg):
    config = SimulationConfig.from_dict(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return FamilySimulation(config, adapter=CanadaAdapter(config)).run()


def pension(cfg):
    """The first pension that the household receives, per month."""
    return next(r.cpp_income for r in run(cfg) if r.cpp_income) / 12


#: Worked out by hand for a job at 50,000 a year from 2005 until each age, with the
#: ceilings growing 2% a year after 2027. Base plan plus first additional plan:
#: 984.77 + 141.28, 1,020.80 + 153.26 and 1,070.85 + 170.37.
PENSION_AT = {60: 1_126.05, 62: 1_174.06, 65: 1_241.22}


@STEPS
@pytest.mark.parametrize('ages', [(60, 62, 65), (65, 62, 60)])
def test_each_compared_age_gets_its_own_pension(step, ages):
    cfg = household(step, ages=ages)
    for age, amount in PENSION_AT.items():
        plan = apply_overlay(cfg, ScenarioOverlay('age', retirement_age=age))
        assert pension(plan) == pytest.approx(amount, abs=0.006)
        assert pension(household(step, ages=[age])) == pytest.approx(amount, abs=0.006)


@STEPS
@pytest.mark.parametrize('scenario, amount', [
    pytest.param([override(70_000, '2027-01-01')], 1_271.27, id='raise'),
    pytest.param([override(32_000, '2027-01-01', '2029-01-01', kind='ei')], 1_063.94,
                 id='layoff'),
    pytest.param([override(0, '2027-01-01')], 763.01, id='stops working'),
])
def test_the_pension_follows_the_pay_of_the_scenario(step, scenario, amount):
    assert pension(household(step, scenario=scenario)) == pytest.approx(amount, abs=0.006)


@STEPS
def test_a_declared_history_wins_over_the_pay(step):
    """20,000 a year until 2015, and nothing in 2030, whatever the job says."""
    history = [{'year': y, 'employment_income': 20_000} for y in range(2005, 2016)]
    history.append({'year': 2030, 'employment_income': None})
    assert pension(household(step, ages=[65], history=history)) == pytest.approx(
        989.83, abs=0.006)


@STEPS
def test_self_employment_counts_net_of_its_expenses_like_a_salary(step):
    """The projection doesn't pay it yet (#599), but the pension already counts it."""
    cfg = household(step, ages=[65], income=work(
        60_000, kind='self_employment', expenses_annual=10_000))
    results = run(cfg)
    assert results[1].primary_income == 0
    assert pension(cfg) == pytest.approx(PENSION_AT[65], abs=0.006)
    assert "isn't in the projected pay yet" in '\n'.join(model_fidelity.render_text(cfg))
    assert "isn't in the projected pay yet" not in '\n'.join(
        model_fidelity.render_text(household(step)))


@STEPS
def test_contributions_and_pension_count_the_same_self_employed_income(step, monkeypatch):
    from countries.canada import cpp_estimator
    charged, counted = [], {}
    stack, estimate = simulation._self_employed_contribution_stack, cpp_estimator.estimate_with_pay

    def recorded_stack(amount, province, year):
        if amount:
            charged.append((year, amount))
        return stack(amount, province, year)

    def recorded_estimate(facts, pay):
        counted.update(pay)
        return estimate(facts, pay)

    monkeypatch.setattr(simulation, '_self_employed_contribution_stack', recorded_stack)
    monkeypatch.setattr(cpp_estimator, 'estimate_with_pay', recorded_estimate)
    run(household(step, scenario=[
        override(80_000, '2027-01-01', kind='self_employment', expenses_annual=30_000)]))
    assert dict(charged) == {year: 50_000 for year in range(2027, 2040)}
    assert {year: counted[year] for year in dict(charged)} == dict(charged)
    assert max(counted) == 2039     # the year before turning 60


@STEPS
@pytest.mark.parametrize('scenario, amount', [
    pytest.param([override(50_000, '2027-01-01', kind='self_employment')], 1_241.22,
                 id='same income'),
    pytest.param([override(0, '2027-01-01', kind='self_employment')], 763.01, id='stops'),
    pytest.param([override(0, '2027-01-01', '2029-01-01', kind='self_employment')],
                 1_180.50, id='two years off'),
])
def test_a_scenario_replaces_the_self_employment_it_names(step, scenario, amount):
    """The declared income isn't counted on the days that the scenario replaces it."""
    declared = work(kind='self_employment')
    assert pension(household(step, ages=[65], income=declared, scenario=scenario)) == (
        pytest.approx(amount, abs=0.006))


def test_a_business_moved_by_the_runway_sweep_is_still_replaced():
    """The sweep moves the scenario to later dates. The entries it moved had lost the
    income they replace, so the pension counted both, and their expenses."""
    declared = work(kind='self_employment')
    cfg = household(ages=[65], income=declared)
    cut = [{'income_id': 'work', 'kind': 'self_employment', 'amount': 60_000,
            'expenses_annual': 10_000, 'from': '2027-01-01', 'to': '2029-01-01'}]
    moved = shift_income_scenario_dates(cut, date(2027, 1, 1), date(2028, 1, 1))
    assert moved == [{**cut[0], 'from': '2028-01-01', 'to': '2030-01-01'}]
    replaced = _apply_income_scenario(cfg, {'primary_segments': moved, 'spouse_segments': []})
    assert pension(replaced) == pytest.approx(PENSION_AT[65], abs=0.006)


def test_a_statement_is_the_same_in_every_plan():
    cfg = household(ages=(60, 65))
    member = cfg['family']['members'][0]
    del member['cpp_estimate_from']
    member.update(cpp_monthly_estimated=1_000, cpp_benefit_source='statement')
    for age in (60, 65):
        assert pension(apply_overlay(cfg, ScenarioOverlay('age', retirement_age=age))) == 1_000


def test_the_loaded_plan_is_not_changed_and_the_objective_reads_the_estimate():
    config = SimulationConfig.from_dict(household())
    before = copy.deepcopy(config.family_members)
    estimated = with_pension_estimates(config).family_members[0]['cpp_monthly_estimated']
    assert config.family_members == before
    assert 'cpp_monthly_estimated' not in before[0]
    scored = objective_cfg(config)['family']['members'][0]['cpp_monthly_estimated']
    assert scored == estimated == pytest.approx(PENSION_AT[60], abs=0.006)
