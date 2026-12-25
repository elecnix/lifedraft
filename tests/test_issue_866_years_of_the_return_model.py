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

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples" / "lifedraft" / "single-run-two-adult" / "input.json")
CRASH = {"type": "stressed", "baseline_rate": 0.06, "crash_year": 2,
         "crash_pct": 0.4, "recovery_years": 3}
RANDOM = {"type": "stochastic", "mean": 0.05, "sigma": 0.1, "seed": 7, "n_years": 50}
REVERTING = {"type": "mean_reverting", "long_term_mean": 0.05,
             "reversion_speed": 0.3, "volatility": 0.1, "initial": 0.05,
             "seed": 7, "n_years": 50}


def household(return_model: dict) -> dict:
    doc = json.loads(EXAMPLE.read_text())
    doc["assumptions"]["return_model"] = return_model
    return doc


def load(return_model: dict, tmp_path: Path) -> dict:
    path = tmp_path / "household.json"
    path.write_text(json.dumps(household(return_model)))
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
