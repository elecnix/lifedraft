"""The yearly charge check must accept what the yearly rules allow (#725).

A home that gains value secures more, so its line of credit may pass 65% of the
home's original value. All figures are made up.
"""
import json
import os
import sys
from dataclasses import replace

import pytest

import output_paths
import simulate
from countries.canada.adapter import CanadaAdapter
from countries.canada.strategies import STRATEGY_BALANCED
from optimizer import GridOptimizer
from rules_leverage import _principal_value_for_year
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import run_invariant, run_path_ctx

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")

_HOME = 500_000
_REVOLVING = 'heloc_within_revolving_limit'  # 65% of the home's value
_ALL_SECURED = 'total_secured_debt_within_charge_limit'  # 80%


def _config(rate):
    """A $390,000 mortgage paid off in 10 years. Each dollar repaid is borrowed
    again on the line, which passes $325,000, 65% of $500,000, near the end."""
    return SimulationConfig(
        projection_years=10, start_year=2026, house_value=_HOME, appreciation_rate=rate,
        mortgage_balance=390_000, amortization_years=10, mortgage_rate=0.05,
        heloc_rate=0.055, margin_available=10_000, heloc_readvance=True,
        investment_return=0.06, savings_rate=0.10,
        family_members=[
            {'role': 'primary', 'birth_year': 1980, 'gross_income': 200_000,
             'retirement_age': 65, 'rrsp_room_accumulated': 0,
             'tfsa_room_accumulated': 20_000}])


def _run(config):
    return FamilySimulation(config, adapter=CanadaAdapter(config),
                            use_readvanceable=True).run()


def _limit(config, index, share):
    return share * _principal_value_for_year(config, config.start_year + index)


def test_a_line_that_grows_with_the_home_is_simulated_to_the_end():
    config = _config(0.03)
    results = _run(config)
    assert len(results) == 10
    assert max(r.heloc_balance for r in results) > 0.65 * _HOME, (
        "this household's line no longer passes 65% of the original value; "
        "pick one that does")
    for i, r in enumerate(results):
        assert r.heloc_balance <= _limit(config, i, 0.65) + 1


def test_the_optimizer_accepts_the_same_household():
    """The two ways of running years share the check, and must agree."""
    config = _config(0.03)
    years, _ = GridOptimizer(config)._run_simulation(
        config, STRATEGY_BALANCED, use_readvanceable=True, lump_sum=0.0)
    assert max(r.heloc_balance for r in years) > 0.65 * _HOME


@pytest.mark.parametrize("name, share", [(_REVOLVING, 0.65), (_ALL_SECURED, 0.80)])
def test_a_debt_over_the_limit_of_the_grown_value_is_still_caught(name, share):
    """The engine's own last year, with the line moved to either side of the
    limit for that year's value."""
    config = _config(0.03)
    results = _run(config)
    limit = _limit(config, 9, share)
    for over, caught in ((-10, 0), (10, 1)):
        line = limit + over - (results[-1].mortgage_balance if share == 0.80 else 0)
        moved = [*results[:-1], replace(results[-1], heloc_balance=line)]
        violations = run_invariant(name, moved, run_path_ctx(config))
        assert len(violations) == caught
        assert all(v.year == 2035 and f"{limit:,.2f}" in v.message for v in violations)


@pytest.mark.parametrize("rate", [None, 0.0])
def test_without_a_growth_rate_the_limits_do_not_move(rate):
    config = _config(rate)
    results = _run(config)
    assert max(r.heloc_balance for r in results) <= 325_000 + 1
    for name, limit, mortgage in ((_REVOLVING, 325_000, 0),
                                  (_ALL_SECURED, 400_000, results[-1].mortgage_balance)):
        for over, caught in ((-10, 0), (10, 1)):
            moved = [*results[:-1],
                     replace(results[-1], heloc_balance=limit + over - mortgage)]
            assert len(run_invariant(name, moved, run_path_ctx(config))) == caught


def _document():
    """The example with a home that gains 3% a year, and a $460,000 mortgage paid
    off in 10 years: the line passes $422,500, 65% of $650,000."""
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    doc["properties"][0]["appreciation_rate"] = 0.03
    mortgage = next(x for x in doc["liabilities"] if x["kind"] == "mortgage")
    line = next(x for x in doc["liabilities"] if x["kind"] == "heloc")
    mortgage["balance"]["amount"] = 460_000
    mortgage["amortization"] = {"years": 10, "payment_monthly": 4_767}
    line["limit"] = 60_000
    decisions = doc["decisions"]
    decisions["horizon"]["until_age"] = 57
    decisions["income"] = decisions["income"][:1]
    choices = decisions["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = [
        {"id": "keep", "label": "No refinance", "cash_out": 0, "amortization_years": 10}]
    return doc


def test_compare_scenarios_ranks_a_household_whose_home_gains_value(
        tmp_path, monkeypatch, capsys):
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(_document()))
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                      "--json", str(report), "--top-n", "5"])
    simulate.main()
    capsys.readouterr()
    ranked = json.loads(report.read_text())
    assert ranked["refused"] == []
    lines = [max(y["heloc_balance"] for y in r["year_by_year"]) for r in ranked["results"]]
    assert max(lines) > 0.65 * 650_000, (
        "no plan's line passes 65% of the original value; pick a household whose does")
