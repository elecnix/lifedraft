"""Issue #278: every committed example also runs in monthly mode.

The committed examples declare yearly steps, so nothing ran them monthly, and
``minimal-two-adult`` crashed there. Examples are discovered the way the examples
guard discovers them, so a new one is covered without an edit here, and an empty
tree fails at collection. Each runs in the mode its ``meta.json`` declares:

* ``simulate``: the one ``FamilySimulation.run()`` that ``tools/examples.py``
  makes, through the same function.
* ``optimize``: two of the sweeps ``optimize.py`` runs. The LTV sweep covers each
  refinance level with its cash-out invested; it is the one that crashed. The
  income-scenario sweep is the headline ranking. Left out, to keep the test short:
  the structure, runway and rate sweeps, the deduction-timing comparison and the
  reports.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
import optimize
import simulation_state
from simulation import FamilySimulation
from test_examples_guard import EXAMPLES, ex
from trajectory_invariants import assert_invariant, assert_run_invariants, run_path_ctx

# Properties of any household's trajectory, beyond the set the engine itself
# asserts on every run.
INVARIANTS = ('no_nan_or_inf', 'no_negative_balances', 'debt_never_negative',
              'acb_le_fmv', 'cash_flow_solvency_identity',
              'ruin_reported_when_shortfall_survives_waterfall')


@pytest.fixture
def engine_runs(monkeypatch):
    """Every engine run made in the test: its config, year steps and results."""
    runs = []
    real_run, real_step = FamilySimulation.run, simulation_state.simulate_year_pure

    def recording_run(self):
        runs.append({'config': self.config, 'steps': []})
        runs[-1]['results'] = real_run(self)
        return runs[-1]['results']

    def recording_step(state, year, *args, **kwargs):
        runs[-1]['steps'].append(year)
        return real_step(state, year, *args, **kwargs)

    monkeypatch.setattr(FamilySimulation, 'run', recording_run)
    monkeypatch.setattr(simulation_state, 'simulate_year_pure', recording_step)
    # A worker process would not share the recorders above.
    monkeypatch.setattr(optimize, '_resolve_workers', lambda: 1)
    return runs


@pytest.mark.parametrize('example_dir', EXAMPLES, ids=ex.example_id)
def test_example_runs_in_monthly_mode(example_dir, engine_runs, tmp_path):
    doc = json.loads((example_dir / 'input.json').read_text(encoding='utf-8'))
    doc['assumptions']['time_step'] = 'monthly'
    monthly_input = tmp_path / 'input.json'
    monthly_input.write_text(json.dumps(doc), encoding='utf-8')

    mode = ex.read_mode(example_dir)
    if mode == 'simulate':
        ex.simulate_once(monthly_input)
    elif mode == 'optimize':
        cfg = input_contract.load_and_map(str(monthly_input))
        for sweep in ('ltv', 'income_scenario'):
            assert optimize.explore(sweep, cfg, str(monthly_input))
    else:
        pytest.fail(f'no monthly run is defined for example mode {mode!r}')

    assert engine_runs, 'non-vacuity: the example must reach the engine'
    for run in engine_runs:
        config = run['config']
        assert config.time_step == 'monthly'
        assert run['steps'] == list(range(config.projection_years))
        assert len(run['results']) == config.projection_years
        assert_run_invariants(run['results'], config)
        for name in INVARIANTS:
            assert_invariant(name, run['results'], run_path_ctx(config))
