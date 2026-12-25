"""Issue #278: every committed example also runs in monthly mode.

The committed examples declare yearly steps, so nothing ran them monthly, and
``minimal-two-adult`` crashed there. Examples are discovered the way the examples
guard discovers them, so a new one is covered without an edit here, and an empty
tree fails at collection. Each runs in the mode its ``meta.json`` declares:

* ``simulate``: the one ``FamilySimulation.run()`` that ``tools/examples.py``
  makes, through the same function.
* ``optimize``: two of the sweeps ``optimize.py`` runs. The LTV sweep covers each
  refinance level with its cash-out invested, and crashed before the fix. The
  income-scenario sweep produces the headline ranking, here with the default
  objective.

Not covered here: the structure, runway, rate, property-funding and
borrow-to-invest sweeps, the asset-location and risk-allocation passes, the
deduction-timing comparison, an example's own objective, and the reports.

No example withdraws cash to invest, and only some borrow a lump sum. So each
household also runs once with both, in amounts chosen here.
"""
import dataclasses
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
import optimize
import simulation_state
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation, SimulationConfig
from test_examples_guard import EXAMPLES, ex
from trajectory_invariants import assert_invariant, run_path_ctx

# Properties of any household's trajectory, beyond the set the engine itself
# asserts on every run.
INVARIANTS = ('no_nan_or_inf', 'no_negative_balances', 'debt_never_negative',
              'acb_le_fmv', 'cash_flow_solvency_identity', 'rrif_minimum_fires_from_71',
              'drawdown_meets_net_target', 'drawdown_shortfall_surfaced')


@pytest.fixture
def engine_runs(monkeypatch):
    """Every engine run made in the test: what it was given, its steps and results."""
    runs = []
    real_run, real_step = FamilySimulation.run, simulation_state.simulate_year_pure

    def recording_run(self):
        # Year-0 costs come out of the borrowed money before it is invested.
        costs = (self.deployment_lag_cost, self.deployment_schedule_cost,
                 self.transaction_cost_year0)
        invested = max(0.0, self.lump_sum - sum(max(0.0, cost) for cost in costs))
        runs.append({'config': self.config, 'lump_invested': invested,
                     'free_cash': self.free_cash, 'steps': [], 'inputs': []})
        runs[-1]['results'] = real_run(self)
        return runs[-1]['results']

    def recording_step(state, year, inputs, **kwargs):
        runs[-1]['steps'].append(year)
        runs[-1]['inputs'].append(inputs)
        return real_step(state=state, year=year, inputs=inputs, **kwargs)

    monkeypatch.setattr(FamilySimulation, 'run', recording_run)
    monkeypatch.setattr(simulation_state, 'simulate_year_pure', recording_step)
    # A worker process would not share the recorders above.
    monkeypatch.setattr(optimize, '_resolve_workers', lambda: 1)
    return runs


def _assert_cash_is_placed_once(run):
    """Year 0 places the run's cash and savings; no later year places the cash.

    The year-0 equality holds while no example has gifts, loan prepayments or
    child savings in year 0. An example that does fails here and needs its term
    added."""
    for year, (inputs, result) in enumerate(zip(run['inputs'], run['results'], strict=True)):
        lump = run['lump_invested'] if year == 0 else 0.0
        free_cash = run['free_cash'] if year == 0 else 0.0
        placed = sum(v for k, v in inputs.allocations.items() if not k.startswith('_'))
        if year == 0:
            assert placed == pytest.approx(lump + free_cash + result.annual_savings)
        else:
            assert placed <= result.annual_savings + 0.01, f'year {year}'
        assert inputs.borrowed_investment == pytest.approx(lump), f'year {year}'
        assert inputs.free_cash_invested == pytest.approx(free_cash), f'year {year}'
        # The interest on the lump's non-registered part is deductible. That part
        # is at most the whole non-registered allocation, and at least what the
        # savings and withdrawn cash cannot account for.
        non_reg = inputs.allocations['non_reg']
        other = result.annual_savings + free_cash
        lump_non_reg = inputs.allocations['_lump_non_reg']
        assert max(0.0, non_reg - other) - 0.01 <= lump_non_reg <= min(lump, non_reg) + 0.01, (
            f'year {year}')
        assert sum(result.contributions.values()) == pytest.approx(
            result.contributions_total), f'year {year}: allocated, but not booked'


def _monthly_input(example_dir, tmp_path):
    doc = json.loads((example_dir / 'input.json').read_text(encoding='utf-8'))
    doc['assumptions']['time_step'] = 'monthly'
    monthly_input = tmp_path / 'input.json'
    monthly_input.write_text(json.dumps(doc), encoding='utf-8')
    return monthly_input


def _assert_runs_are_sound(engine_runs):
    assert engine_runs, 'non-vacuity: the example must reach the engine'
    for run in engine_runs:
        config = run['config']
        assert config.time_step == 'monthly'
        assert run['steps'] == list(range(config.projection_years))
        assert len(run['results']) == config.projection_years
        _assert_cash_is_placed_once(run)
        births = [adult['birth_year'] for adult in config.adults()]
        ctx = {**run_path_ctx(config), 'primary_birth_year': births[0],
               'spouse_birth_year': births[1] if len(births) > 1 else 0}
        for name in INVARIANTS:
            assert_invariant(name, run['results'], ctx)


@pytest.mark.parametrize('example_dir', EXAMPLES, ids=ex.example_id)
def test_example_runs_in_monthly_mode(example_dir, engine_runs, tmp_path):
    monthly_input = _monthly_input(example_dir, tmp_path)
    mode = ex.read_mode(example_dir)
    if mode == 'simulate':
        ex.simulate_once(monthly_input)
    elif mode == 'optimize':
        cfg = input_contract.load_and_map(str(monthly_input))
        for sweep in ('ltv', 'income_scenario'):
            rows = optimize.explore(sweep, cfg, str(monthly_input))
            assert any(not row.get('refinance_refused') for row in rows), sweep
    else:
        pytest.fail(f'no monthly run is defined for example mode {mode!r}')
    _assert_runs_are_sound(engine_runs)


@pytest.mark.parametrize('example_dir', EXAMPLES, ids=ex.example_id)
def test_example_household_deploys_year_0_cash_in_monthly_mode(example_dir, engine_runs, tmp_path):
    config = SimulationConfig.from_dict(
        input_contract.load_and_map(str(_monthly_input(example_dir, tmp_path))))
    # 1,000,000 borrowed: all the room left on the line, and the rest from the mortgage.
    room = config.margin_available
    config = dataclasses.replace(config, transaction_cost_year0=5_000.0,
                                 cash_out=1_000_000.0 - room)
    # The withdrawn cash is placed first and fits in registered room. The lump then
    # fills the rest, so its remainder and all the savings are non-registered.
    FamilySimulation(config, adapter=CanadaAdapter(config),
                     line_draw=room, free_cash=50_000.0).run()
    _assert_runs_are_sound(engine_runs)
    allocations = engine_runs[0]['inputs'][0].allocations
    assert allocations['_lump_non_reg'] > 0, 'non-vacuity: the lump must overflow'
    assert allocations['_lump_non_reg'] == pytest.approx(
        allocations['non_reg'] - engine_runs[0]['results'][0].annual_savings)
