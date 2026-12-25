"""Issue #866: a crash after the end of the plan, or fewer random returns than
the plan has years, is refused when the document is loaded.

Every case starts from the shipped single-run household, whose plan goes from
2026 to 2075, and goes through ``input_contract.load_and_map``.
"""

import json
from pathlib import Path

import pytest

import input_contract
import sweep
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from return_model import ReturnModel
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples" / "lifedraft" / "single-run-two-adult" / "input.json")
CRASH = {"type": "stressed", "baseline_rate": 0.06, "crash_year": 2,
         "crash_pct": 0.4, "recovery_years": 3}
RANDOM = {"type": "stochastic", "mean": 0.05, "sigma": 0.1, "seed": 7, "n_years": 50}
REVERTING = {"type": "mean_reverting", "long_term_mean": 0.05,
             "reversion_speed": 0.3, "volatility": 0.1, "initial": 0.05,
             "seed": 7, "n_years": 50}


def household(return_model: dict, until_age: int = 95) -> dict:
    doc = json.loads(EXAMPLE.read_text())
    doc["assumptions"]["return_model"] = return_model
    doc["decisions"]["horizon"]["until_age"] = until_age
    return doc


def load(return_model: dict, tmp_path: Path, until_age: int = 95) -> dict:
    path = tmp_path / "household.json"
    path.write_text(json.dumps(household(return_model, until_age)))
    return input_contract.load_and_map(str(path))


PAST_THE_END = ("assumptions/return_model/crash_year: {} is past the end of the plan. "
                "It counts years from the start: 0 is 2026 and 49 is 2075.")


@pytest.mark.parametrize("crash_year, what_to_type", [
    (50, ""),
    (2025, ""),
    (2026, " For a crash in 2026, type 0."),
    (2030, " For a crash in 2030, type 4."),
    (2075, " For a crash in 2075, type 49."),
    (2076, "")])
def test_a_crash_past_the_end_of_the_plan_is_refused(crash_year, what_to_type, tmp_path):
    with pytest.raises(ContractAdaptationError) as refusal:
        load({**CRASH, "crash_year": crash_year}, tmp_path)
    assert str(refusal.value) == PAST_THE_END.format(crash_year) + what_to_type


@pytest.mark.parametrize("crash_year", [0, 49])
def test_a_crash_inside_the_plan_loads(crash_year, tmp_path):
    mapped = load({**CRASH, "crash_year": crash_year}, tmp_path)
    assert mapped["return_model"]["crash_year"] == crash_year


@pytest.mark.parametrize("model", [RANDOM, REVERTING], ids=lambda model: model["type"])
@pytest.mark.parametrize("n_years", [1, 49])
def test_fewer_random_returns_than_years_are_refused(model, n_years, tmp_path):
    with pytest.raises(ContractAdaptationError) as refusal:
        load({**model, "n_years": n_years}, tmp_path)
    assert str(refusal.value) == (
        f"assumptions/return_model/n_years: {n_years} is shorter than the plan: "
        "at least 50 years are needed.")


@pytest.mark.parametrize("model", [RANDOM, REVERTING], ids=lambda model: model["type"])
@pytest.mark.parametrize("n_years", [50, 60])
def test_a_random_return_for_every_year_loads(model, n_years, tmp_path):
    assert load({**model, "n_years": n_years}, tmp_path)["return_model"]["n_years"] == n_years


@pytest.mark.parametrize("rates", [[0.02], [0.02] * 60])
def test_a_list_of_rates_of_any_length_loads(rates, tmp_path):
    """``fallback`` covers the years after a short list, and the extra rates of
    a long one aren't used."""
    load({"type": "variable", "rates": rates, "fallback": 0.04}, tmp_path)


@pytest.mark.parametrize("return_model, until_age, message", [
    ({**CRASH, "crash_year": 45}, 85, "crash_year: 45 is past the end of the plan"),
    (RANDOM, 96, "n_years: 50 is shorter than the plan: at least 51")])
def test_a_sweep_of_the_plans_length_checks_the_return_model(
        return_model, until_age, message, monkeypatch):
    monkeypatch.setattr(sweep, "_anchor_identity", lambda doc, objective: None)
    monkeypatch.setattr(sweep, "run_optimization", lambda *args, **kwargs: pytest.fail(
        "the plan reached the optimizer"))
    with pytest.raises(ContractAdaptationError, match=message):
        sweep.run_axis_sweep(household(return_model),
                             "decisions.horizon.until_age", [until_age])


# ── A mean-reverting model may leave out its number of returns ────────────

LEFT_OUT = {key: value for key, value in REVERTING.items() if key != "n_years"}


def simulate(return_model: dict, tmp_path: Path, until_age: int):
    config = SimulationConfig.from_dict(load(return_model, tmp_path, until_age))
    simulation = FamilySimulation(config, adapter=CanadaAdapter(config))
    return simulation, simulation.run()


def test_a_long_plan_draws_a_return_for_each_of_its_years(tmp_path):
    simulation, years = simulate(LEFT_OUT, tmp_path, until_age=105)
    assert len(years) == 60
    last_ten = [simulation.return_model.return_for_year(y) for y in range(50, 60)]
    assert LEFT_OUT["long_term_mean"] not in last_ten
    assert len(set(last_ten)) == 10


@pytest.mark.parametrize("until_age, length", [(95, 50), (75, 30)])
def test_a_plan_of_fifty_years_or_less_keeps_its_result(until_age, length, tmp_path):
    """The engine drew 50 returns before. The first ones don't depend on how
    many are drawn."""
    _, left_out = simulate(LEFT_OUT, tmp_path, until_age)
    _, fifty = simulate({**LEFT_OUT, "n_years": 50}, tmp_path, until_age)
    assert len(left_out) == length
    assert [y.total_assets for y in left_out] == [y.total_assets for y in fifty]


def test_a_sweep_that_lengthens_the_plan_draws_more_returns(monkeypatch):
    drawn = []

    def record(internal, **_):
        drawn.append(internal["return_model"]["n_years"])
        raise StopIteration

    monkeypatch.setattr(sweep, "_anchor_identity", lambda doc, objective: None)
    monkeypatch.setattr(sweep, "run_optimization", record)
    doc = household(LEFT_OUT)
    for until_age in (95, 105):
        with pytest.raises(StopIteration):
            sweep.run_axis_sweep(doc, "decisions.horizon.until_age", [until_age])
    assert drawn == [50, 60]
    assert "n_years" not in doc["assumptions"]["return_model"]


def test_the_engine_has_no_number_of_its_own():
    with pytest.raises(ValueError, match="does not declare n_years$"):
        ReturnModel.from_dict(LEFT_OUT)
