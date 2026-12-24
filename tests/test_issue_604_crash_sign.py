"""Issue #604: a declared return model reaches the projection as declared, and
``crash_pct`` is the size of the market fall.

Every case starts from a household document (the simulate-mode example) and
drives ``load_and_map`` and ``FamilySimulation.run()``.
"""

import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from config_access import resolve_return_rate
import return_model
from return_model import ReturnModel
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples" / "lifedraft" / "single-run-two-adult" / "input.json")


def _simulate(return_model: dict, tmp_path: Path):
    doc = json.loads(EXAMPLE.read_text())
    doc["assumptions"]["return_model"] = return_model
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    sim = FamilySimulation(config, adapter=CanadaAdapter(config))
    return sim, sim.run()


def _stressed(**declared) -> dict:
    return {"type": "stressed", "baseline_rate": 0.06, "crash_year": 2,
            "crash_pct": 0.4, "recovery_years": 3, **declared}


MEAN_REVERTING = {"type": "mean_reverting", "long_term_mean": 0.03,
                  "reversion_speed": 0.3, "volatility": 0.0, "initial": 0.03,
                  "seed": 7}


def test_a_declared_crash_is_a_loss(tmp_path):
    sim, crashed = _simulate(_stressed(), tmp_path)
    assert sim.return_model.return_for_year(2) == -0.4
    _, calm = _simulate({"type": "fixed", "rate": 0.06}, tmp_path)
    assert crashed[-1].total_assets < calm[-1].total_assets


def test_the_projection_uses_the_declared_year_size_and_baseline(tmp_path):
    """Values far from the engine's defaults, so a default cannot pass for
    the declaration."""
    sim, _ = _simulate(_stressed(crash_year=4, crash_pct=0.1), tmp_path)
    assert [sim.return_model.return_for_year(y) for y in range(5)] == [
        0.06, 0.06, 0.06, 0.06, -0.1]


def test_the_projection_uses_the_declared_mean_reverting_model(tmp_path):
    """With no volatility, starting at its mean, the model is a steady 3%."""
    sim, reverting = _simulate(MEAN_REVERTING, tmp_path)
    assert [sim.return_model.return_for_year(y) for y in range(5)] == \
        pytest.approx([0.03] * 5)
    _, steady = _simulate({"type": "fixed", "rate": 0.03}, tmp_path)
    assert reverting[-1].total_assets == pytest.approx(steady[-1].total_assets)


@pytest.mark.parametrize("declared", [
    {"type": "fixed", "rate": 0.05},
    {"type": "variable", "rates": [0.02, 0.09], "fallback": 0.04},
    {"type": "stochastic", "mean": 0.05, "sigma": 0.1, "seed": 7, "n_years": 60},
    {**MEAN_REVERTING, "volatility": 0.02, "initial": 0.09},
    _stressed(crash_year=4, crash_pct=0.1),
], ids=lambda declared: declared["type"])
def test_the_engine_and_the_sweeps_read_the_same_returns(declared, tmp_path):
    sim, _ = _simulate(declared, tmp_path)
    cfg = {"return_model": declared}
    assert [sim.return_model.return_for_year(y) for y in range(10)] == \
        [resolve_return_rate(cfg, y) for y in range(10)]


@pytest.mark.parametrize("key", [
    key for key in _stressed() | MEAN_REVERTING if key != "type"])
def test_a_missing_value_is_refused_by_name(key):
    declared = _stressed() if key in _stressed() else dict(MEAN_REVERTING)
    del declared[key]
    with pytest.raises(ValueError, match=rf"does not declare {key}"):
        ReturnModel.from_dict(declared)


@pytest.mark.parametrize("crash_pct", [-0.4, 1.5])
def test_the_engine_refuses_a_value_outside_the_convention(crash_pct):
    with pytest.raises(ValueError, match=r"crash_pct.*from 0 to 1"):
        ReturnModel(type="stressed", rate=0.06, crash_year=2,
                    crash_pct=crash_pct, recovery_years=3)


# ── Building a model directly follows the same rule ──────────────────

COMPLETE = {
    "fixed": {"rate": 0.05},
    "variable": {"rates": [0.02], "fallback": 0.04},
    "stochastic": {"mean": 0.05, "sigma": 0.1, "seed": 7, "n_years": 10},
    "mean_reverting": {"long_term_mean": 0.03, "reversion_speed": 0.3,
                       "volatility": 0.02, "initial": 0.03, "seed": 7},
    "stressed": {"baseline_rate": 0.06, "crash_year": 2, "crash_pct": 0.4,
                 "recovery_years": 3},
}
EACH_REQUIRED_VALUE = [(kind, key) for kind, values in COMPLETE.items()
                       for key in values]
HELPERS = {
    "fixed": return_model.FixedReturn,
    "variable": return_model.VariableReturn,
    "stochastic": return_model.StochasticReturn,
    "mean_reverting": return_model.MeanRevertingReturn,
    "stressed": return_model.StressedReturn,
}


def _fields(kind, values):
    """The class calls the stressed baseline ``rate``."""
    return {("rate" if key == "baseline_rate" else key): value
            for key, value in values.items()} if kind == "stressed" else values


@pytest.mark.parametrize("kind, key", EACH_REQUIRED_VALUE)
def test_the_class_refuses_a_missing_value_by_its_document_name(kind, key):
    values = {k: v for k, v in COMPLETE[kind].items() if k != key}
    with pytest.raises(ValueError, match=rf"does not declare {key}$"):
        ReturnModel(type=kind, **_fields(kind, values))


@pytest.mark.parametrize("kind, key", EACH_REQUIRED_VALUE)
def test_a_helper_fills_no_missing_value(kind, key):
    values = {k: v for k, v in COMPLETE[kind].items() if k != key}
    with pytest.raises(ValueError, match=rf"does not declare {key}$"):
        HELPERS[kind](**values)


@pytest.mark.parametrize("kind", COMPLETE)
def test_zero_is_a_declared_value(kind):
    zeros = {k: ([] if k == "rates" else 0) for k in COMPLETE[kind]}
    if kind == "stochastic":
        zeros["n_years"] = 1
    model = ReturnModel(type=kind, **_fields(kind, zeros))
    assert model.return_for_year(0) == 0
    assert HELPERS[kind](**zeros).return_for_year(0) == 0


def test_there_is_no_second_parser():
    assert not hasattr(return_model, "build_return_model")


def test_a_stressed_model_round_trips():
    declared = _stressed()
    assert ReturnModel.from_dict(declared).to_dict() == declared


def test_every_risk_path_draws_from_the_declared_mean_reverting_model(
        tmp_path, monkeypatch):
    """The optimizer's risk ensemble (#937) re-seeds the declared model for
    each path; each one must keep the declared mean and volatility."""
    import optimize

    declared = {**MEAN_REVERTING, "volatility": 0.02}
    doc = json.loads(EXAMPLE.read_text())
    doc["assumptions"]["return_model"] = declared
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))

    models = []

    class Recorder:
        def __init__(self, return_model, **_):
            models.append(return_model)

        def run(self):
            return []

    class Score:
        def evaluate(self, results, cfg):
            return 0.0

    monkeypatch.setattr(optimize, "FamilySimulation", Recorder)
    monkeypatch.setattr(optimize, "RISK_ENSEMBLE_PATHS", 3)
    optimize._risk_ensemble_scores(
        config, None, None, None, False, False, 0.0, 0.0, Score(), {})

    assert [(m.long_term_mean, m.volatility, m.initial) for m in models] == [
        (0.03, 0.02, 0.03)] * 3
    assert len({m.seed for m in models}) == 3


# ── Readers of a value only one type declares keep their sampling ────

def test_monte_carlo_sensitivity_wraps_a_model_without_a_horizon(monkeypatch):
    """A variable model declares no ``n_years``: its path wraps after 50."""
    import sensitivity

    sampled = []

    def record(config, overlay):
        sampled.append(overlay.investment_return)
        return {}

    monkeypatch.setattr(sensitivity, "run_scenario", record)
    sensitivity.monte_carlo(
        SimulationConfig(), n_simulations=51,
        return_model=return_model.VariableReturn(rates=[0.08], fallback=0.02))

    assert (sampled[0], sampled[1], sampled[50]) == pytest.approx(
        (0.08, 0.02, 0.08))


def test_monte_carlo_optimizer_samples_a_fixed_model_as_before(monkeypatch):
    """Its paths are stochastic whatever the declared type; a model with no
    mean or sigma is sampled at 7% and 15% (#608)."""
    import monte_carlo_optimizer
    from test_monte_carlo_optimizer import STRATEGY_BALANCED, _make_config

    drawn = []

    def record(**values):
        drawn.append((values["mean"], values["sigma"]))
        return return_model.StochasticReturn(**values)

    monkeypatch.setattr(monte_carlo_optimizer, "StochasticReturn", record)
    monte_carlo_optimizer.MonteCarloOptimizer(
        _make_config(), n_simulations=2).optimize(
            strategies=[STRATEGY_BALANCED], use_readvanceable_options=[True],
            deduct_later_options=[False])

    assert drawn == [(0.07, 0.15)] * 2


def test_a_mean_reverting_model_runs_fifty_years_unless_said():
    assert ReturnModel(type="mean_reverting",
                       **COMPLETE["mean_reverting"]).n_years == 50
