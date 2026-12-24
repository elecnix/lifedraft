"""Issue #616: a declared yearly return is what a full year earns, in both modes.

The monthly run turned it into another yearly rate: 6% became 6.17%, and a crash
of 40% became one of 33.4%. An account's own ``expected_return`` was not turned,
so one monthly run gave the same declared rate two meanings.

The shipped household is used because its monthly contributions add up to its
yearly ones, so the two modes have no other reason to differ.
"""

import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_899_nadult_accumulators import (
    _add_accumulator_adult, _load_example, _two_generation_subset,
)

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
RATE = 0.06
CRASH = {'type': 'stressed', 'baseline_rate': RATE, 'crash_year': 2,
         'crash_pct': 0.4, 'recovery_years': 3}


def _run(tmp_path, time_step, *, return_model=None, rrsp_return=None):
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    assert doc['assumptions']['return_model'] == {'type': 'fixed', 'rate': RATE}
    doc['assumptions']['time_step'] = time_step
    if return_model is not None:
        doc['assumptions']['return_model'] = return_model
    if rrsp_return is not None:
        for account in doc['accounts']:
            if account['kind'] in ('rrsp', 'spousal_rrsp'):
                account['expected_return'] = rrsp_return
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    cfg = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


def _assert_same_totals(expected, actual):
    for a, b in zip(expected, actual, strict=True):
        assert b.total_assets == pytest.approx(a.total_assets, abs=0.01), a.year


@pytest.mark.parametrize('return_model', [None, CRASH], ids=['fixed', 'crash'])
def test_both_modes_give_the_same_totals_every_year(tmp_path, return_model):
    _assert_same_totals(_run(tmp_path, 'yearly', return_model=return_model),
                        _run(tmp_path, 'monthly', return_model=return_model))


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_crash_of_40_percent_is_a_year_at_minus_40(tmp_path, time_step):
    """The LIRA takes no contribution, withdrawal, fee or withholding tax here,
    so it shows the rate."""
    lira = [r.lira_balance for r in _run(tmp_path, time_step, return_model=CRASH)]
    assert lira[0] / 38_000 - 1 == pytest.approx(RATE)
    assert lira[2] / lira[1] - 1 == pytest.approx(-0.40)


def test_declaring_the_households_own_return_changes_nothing_in_monthly_mode(tmp_path):
    _assert_same_totals(_run(tmp_path, 'monthly'),
                        _run(tmp_path, 'monthly', rrsp_return=RATE))


def test_a_third_adults_accounts_grow_the_same_in_both_modes():
    """A further adult's accounts are grown by their own call, outside the year step."""
    accounts = {}
    for time_step in ('yearly', 'monthly'):
        doc = _add_accumulator_adult(_two_generation_subset(_load_example()))
        doc['assumptions']['time_step'] = time_step
        cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
        cfg.projection_years = 5
        sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
        sim.run()
        canada = sim._state.jurisdiction_state['canada']
        accounts[time_step] = [canada['adult_rrsp']['ac']['own'],
                               canada['adult_tfsa']['ac']['balance']]
    assert min(accounts['yearly']) > 0
    assert accounts['monthly'] == pytest.approx(accounts['yearly'], abs=0.01)
