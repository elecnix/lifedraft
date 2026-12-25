"""Issue #618, first step: a person's dated pay is in two lists, and nowhere else."""
import copy
import json
import warnings

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from optimize import _apply_income_scenario
from scenario_discovery import discover_anchors
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_830_pension_per_plan import household, override, work


def two_jobs():
    """One job ended in March of the snapshot year, one started in April and one starts
    in 2028. A business runs beside them."""
    cfg = household()
    doc_member = {'incomes': [
        {**work(60_000, '2005-01-01', '2026-03-01'), 'id': 'ended'},
        {**work(70_000, '2026-04-01', '2028-01-01'), 'id': 'held'},
        {**work(80_000, '2028-01-01'), 'id': 'later'},
        {**work(9_000, '2020-01-01', kind='self_employment', expenses_annual=1_000),
         'id': 'business'},
        {**work(50_000, '2001-01-01', '2026-01-01'), 'id': 'over'}]}
    from contract_people import _income_streams
    cfg['family']['members'][0].update(
        gross_income=78_000, incomes=_income_streams(doc_member, '2026-07-12'))
    return cfg


def run(config):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return FamilySimulation(config, adapter=CanadaAdapter(config)).run()


def test_each_income_keeps_its_dates_and_its_state_at_the_snapshot():
    streams = two_jobs()['family']['members'][0]['incomes']
    assert [(s['id'], s['at_snapshot'], s['from'], s['to'], s['expenses_annual'])
            for s in streams] == [
        ('ended', 'ended', '2005-01-01', '2026-03-01', None),
        ('held', 'held', '2026-04-01', '2028-01-01', None),
        ('later', 'later', '2028-01-01', None, None),
        ('business', 'held', '2020-01-01', None, 1_000)]


def test_the_pay_follows_the_dates_of_each_job():
    paid = [r.primary_income for r in run(SimulationConfig.from_dict(two_jobs()))[:3]]
    assert paid == pytest.approx(
        [60_000 * 59 / 365 + 70_000 * 275 / 365 + 8_000, 78_000, 88_000])


@pytest.mark.parametrize('step', ['yearly', 'monthly'])
def test_a_saved_configuration_gives_the_same_results(step):
    jobs = two_jobs()
    jobs['assumptions']['time_step'] = step
    cut = household(step, scenario=[override(32_000, '2027-01-01', '2029-01-01', kind='ei')])
    for cfg in (jobs, cut):
        config = SimulationConfig.from_dict(cfg)
        again = SimulationConfig.from_dict(json.loads(json.dumps(config.to_dict())))
        assert run(again) == run(config)


@pytest.mark.parametrize('key', ['income_segments', 'income_starts', 'income_stops',
                                 'income_ended'])
def test_a_configuration_with_an_old_list_is_refused(key):
    cfg = household()
    cfg['family']['members'][0][key] = []
    with pytest.raises(ValueError, match=f"'primary' has .*{key}.*nothing reads any more"):
        SimulationConfig.from_dict(cfg)


def test_a_scenario_leaves_the_loaded_household_alone():
    from test_input_contract import _load_example, _two_generation_subset
    cfg = input_contract.to_internal_config(_two_generation_subset(_load_example()))
    before = copy.deepcopy(cfg)
    for anchor in discover_anchors(cfg)['income']:
        _apply_income_scenario(cfg, anchor)
    assert cfg == before


def test_a_scenario_reaches_the_second_adult_only():
    cfg = household()
    cfg['family']['members'][1].update(gross_income=0, incomes=[
        {**work(0, '2020-01-01'), 'id': 'other', 'at_snapshot': 'held'}])
    cut = {**override(32_000, '2027-01-01', '2028-01-01', kind='ei'), 'income_id': 'other'}
    changed = _apply_income_scenario(cfg, {'primary_segments': [], 'spouse_segments': [cut]})
    results = run(SimulationConfig.from_dict(changed))
    assert [r.spouse_income for r in results[:3]] == [0, 32_000, 0]
    assert [r.primary_income for r in results[:3]] == [50_000] * 3
