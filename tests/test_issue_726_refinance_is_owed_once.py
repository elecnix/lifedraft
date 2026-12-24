"""A refinance is owed once, on the mortgage (#726). The home-equity line opens
with what was really drawn from it, whatever room the refinance leaves.

The home is worth $651,000. The household owes $340,000 on its mortgage and
nothing on its $150,000 line, so refinancing by $83,000 leaves $67,000 of room.
All figures are made up.

The tests read the debts each engine starts its first year with, through the
commands' own functions.
"""
import copy
import json
import os

import pytest

import input_contract
import optimizer
from countries.canada.strategies import STRATEGY_BALANCED
from optimize import run_optimization
from optimizer import GridOptimizer
from output_plugins import HtmlReport
from property_structure import apply_sourcing_overlay, apply_structure_overlay
from scenario_overlay import ScenarioOverlay, apply_overlay
from scipy_optimizer import ScipyOptimizer
from simulate import evaluate_overlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import StrategyEngine

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")
_HOME, _MORTGAGE, _LINE = 651_000, 340_000, 150_000
_BALANCED = {"rrsp_pct": 0.5, "spousal_rrsp_pct": 0.1, "tfsa_pct": 0.2,
             "fhsa_pct": 0.0, "resp_pct": 0.1, "non_reg_pct": 0.1}

# The false debt main books on the line: 0, 67,000, 34,000, 2,000 and 0.
refinances = pytest.mark.parametrize("cash_out", [0, 83_000, 116_000, 148_000, 180_000])
draws = pytest.mark.parametrize("fraction", [0.0, 0.5, 1.0])


def _household(drawn=0):
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    doc["properties"][0]["value"]["amount"] = _HOME
    line = next(x for x in doc["liabilities"] if x["kind"] == "heloc")
    line["balance"]["amount"] = drawn
    choices = doc["decisions"]["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = []
    doc["decisions"]["horizon"]["until_age"] = 48
    return input_contract.to_internal_config(doc)


def _refinance(cash_out, fraction=0.0):
    return ScenarioOverlay(label="Refinance", cash_out=cash_out, mortgage_rate=0.05,
                           ltv=(_MORTGAGE + cash_out) / _HOME, draw_fraction=fraction,
                           refinance_amortization_years=25)


def _really_drawn(cash_out, fraction, already=0):
    """What the plan draws from the room the refinance leaves on the line."""
    return fraction * max(0, _LINE - already - cash_out)


class _Runs(list):
    """One entry for each simulation: its opening mortgage and line, and the
    borrowed money it invests in the first year."""

    @property
    def debts(self):
        return [(run["mortgage"], run["line"]) for run in self]


@pytest.fixture
def runs(monkeypatch):
    seen = _Runs()
    depth = []
    run, step, fill = (FamilySimulation.run, optimizer.simulate_year,
                       StrategyEngine.fill_room)

    def opening(state):
        seen.append({"mortgage": state.mortgage_balance, "line": state.heloc_balance,
                     "invested": 0.0})

    def family_run(self):
        opening(self._state)
        results = run(self)
        seen[-1]["line_trace"] = self._state.jurisdiction_state["canada"]["margin_tracing"]
        return results

    def optimizer_year(state, year, ctx):
        if year == 0:
            opening(state)
        return step(state, year, ctx)

    def fill_room(self, amount, *args, **kwargs):
        if not depth and seen:
            seen[-1]["invested"] += amount
        depth.append(1)
        try:
            return fill(self, amount, *args, **kwargs)
        finally:
            depth.pop()

    monkeypatch.setattr(FamilySimulation, "run", family_run)
    monkeypatch.setattr(optimizer, "simulate_year", optimizer_year)
    monkeypatch.setattr(StrategyEngine, "fill_room", fill_room)
    return seen


def _compare(cfg, cash_out, fraction):
    """compare-scenarios, and its Monte Carlo step."""
    evaluate_overlay(cfg, _refinance(cash_out, fraction), strategy_alloc=_BALANCED)


def _optimize(cfg, cash_out, fraction):
    """The optimize command."""
    run_optimization(cfg, overlay=_refinance(cash_out),
                     draw_fraction_options=[fraction], include_year_by_year=False)


def _grid(cfg, cash_out, fraction):
    """The grid search, which names the refinance by its loan-to-value."""
    GridOptimizer(SimulationConfig.from_dict(cfg)).optimize(
        strategies=[STRATEGY_BALANCED], use_readvanceable_options=[False],
        deduct_later_options=[False], draw_fraction_options=[fraction],
        income_overrides=[None],
        ltv_levels=[(_MORTGAGE + cash_out) / _HOME if cash_out else 0.0],
        refinance_amortization_years=25)


every_path = pytest.mark.parametrize("path", [_compare, _optimize, _grid])


@every_path
@draws
@refinances
def test_the_household_opens_with_what_it_borrowed(runs, path, cash_out, fraction):
    path(_household(), cash_out, fraction)
    assert runs
    for mortgage, line in runs.debts:
        assert mortgage == pytest.approx(_MORTGAGE + cash_out, abs=0.01)
        assert line == pytest.approx(_really_drawn(cash_out, fraction), abs=0.01)


@every_path
def test_a_balance_already_drawn_is_kept(runs, path):
    path(_household(drawn=40_000), 30_000, 0.0)
    assert runs
    for mortgage, line in runs.debts:
        assert mortgage == pytest.approx(_MORTGAGE + 30_000, abs=0.01)
        assert line == pytest.approx(40_000, abs=0.01)


@every_path
@draws
@refinances
def test_the_money_invested_is_the_money_newly_owed(runs, path, cash_out, fraction):
    path(_household(), cash_out, fraction)
    assert runs
    for run in runs:
        assert run["invested"] == pytest.approx(
            run["mortgage"] + run["line"] - _MORTGAGE, abs=0.01)


def test_the_continuous_search_draws_nothing_from_the_line(runs):
    ScipyOptimizer(SimulationConfig.from_dict(_household())).optimize(
        strategies=[STRATEGY_BALANCED], refinance_amortization_years=25)
    assert any(mortgage > _MORTGAGE + 1 for mortgage, _ in runs.debts)
    assert {line for _, line in runs.debts} == {0.0}


@pytest.mark.parametrize("path", [_compare, _optimize])
@draws
def test_only_a_real_draw_has_deductible_interest_on_the_line(runs, path, fraction):
    path(_household(), 83_000, fraction)
    assert runs
    for run in runs:
        assert run["line_trace"]["total_advances"] == pytest.approx(
            _really_drawn(83_000, fraction), abs=0.01)


@pytest.mark.parametrize("fraction", [0.0, 0.5])
def test_the_cash_flow_table_follows_the_ranked_plan(runs, fraction):
    row = {"cash_out": 83_000, "readvanceable_mortgage": False, "deduct_later": False,
           "draw_fraction": fraction}
    HtmlReport([], _household())._compute_yearly_cashflow(row, STRATEGY_BALANCED)
    assert runs.debts == [(_MORTGAGE + 83_000, _really_drawn(83_000, fraction))]


@pytest.mark.parametrize("share, on_the_line", [(0.0, 0), (0.1, 49_000), (0.3, 83_000)])
def test_a_structure_takes_its_part_of_the_refinance_from_the_line(runs, share, on_the_line):
    """Comparing structures moves the line's part off the mortgage first, so
    this part of the refinance is a real draw."""
    cfg = apply_overlay(copy.deepcopy(_household()), _refinance(83_000))
    cfg["property"] = apply_sourcing_overlay(cfg["property"], {
        "id": "split", "label": "Split", "revolving_share": share,
        "revolving_rate": 0.0545, "revolving_rate_type": "variable"})
    run_optimization(cfg, draw_fraction_options=[0.0], include_year_by_year=False)
    assert runs
    for mortgage, line in runs.debts:
        assert line == pytest.approx(on_the_line, abs=0.01)
        assert mortgage + line == pytest.approx(_MORTGAGE + 83_000, abs=0.01)


@pytest.mark.parametrize("line", [67_000, 100_000, 150_000])
def test_a_structure_in_tranches_invests_what_it_newly_owes(runs, line):
    """The tranches share the $490,000 the home secures after the refinance:
    the house, the investment, and the line."""
    cfg = apply_overlay(copy.deepcopy(_household()), _refinance(83_000))
    cfg["property"] = apply_structure_overlay(cfg["property"], {
        "id": "tranches", "label": "Tranches",
        "tranches": [{"kind": "house"}, {"kind": "investment", "deductible": True},
                     {"kind": "line"}],
        "revolving_rate": 0.0545, "revolving_rate_type": "variable",
        "tranche_amounts": {"house": _MORTGAGE, "investment": 150_000 - line,
                            "line": line}})
    run_optimization(cfg, draw_fraction_options=[0.0], include_year_by_year=False)
    assert runs
    for run in runs:
        assert run["invested"] == pytest.approx(
            run["mortgage"] + run["line"] - _MORTGAGE, abs=0.01)
