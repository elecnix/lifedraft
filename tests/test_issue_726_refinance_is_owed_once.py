"""A refinance is owed once, on the mortgage (#726). The home-equity line opens
with what was really drawn from it, whatever room the refinance leaves.

The home is worth $651,000. The household owes $340,000 on its mortgage and
nothing on its $150,000 line, so refinancing by $83,000 leaves $67,000 of room.
All figures are made up.

The tests read the debts each engine starts its first year with, through the
commands' own functions.
"""
import copy
import dataclasses
import json
import os
import re

import pytest

import input_contract
import optimize
import optimizer
import output_paths
from charge_limits import ChargeLimitExceededError
from countries.canada.adapter import CanadaAdapter
from countries.canada.strategies import STRATEGY_BALANCED
from objective import MAX_NET_BENEFIT
from optimize import explore, run_optimization, simulated_deduct_timing
from optimizer import GridOptimizer
from output_plugins import HtmlReport, _print_structure_report_for_basis
from property_structure import apply_sourcing_overlay, apply_structure_overlay
from scenario_overlay import ScenarioOverlay, apply_ltv_overlay, apply_overlay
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

    # Money taken out of the RESP for studies would be counted as invested too.
    monkeypatch.setattr("rules_registered_plans._reinvest_study_withdrawals",
                        lambda ws, ctx, amount: None)
    # A worker process would not share these recorders.
    monkeypatch.setattr(optimize, "_resolve_workers", lambda: 1)
    monkeypatch.setattr(FamilySimulation, "run", family_run)
    monkeypatch.setattr(optimizer, "simulate_year", optimizer_year)
    monkeypatch.setattr(StrategyEngine, "fill_room", fill_room)
    return seen


def _compare(cfg, cash_out, fraction):
    """compare-scenarios."""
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


@draws
@pytest.mark.parametrize("cash_out", [0, 83_000])
def test_a_monthly_run_borrows_and_invests_the_same(runs, cash_out, fraction):
    config = SimulationConfig.from_dict(apply_overlay(_household(), _refinance(cash_out)))
    config = dataclasses.replace(config, time_step="monthly")
    _simulate(config, line_draw=config.line_draw(fraction)).run()
    drawn = _really_drawn(cash_out, fraction)
    assert runs.debts == [(_MORTGAGE + cash_out, pytest.approx(drawn, abs=0.01))]
    assert runs[0]["invested"] == pytest.approx(cash_out + drawn, abs=0.01)


def test_borrowing_to_invest_draws_the_amount_asked(runs, monkeypatch, tmp_path):
    """$40,000 is already drawn, and the option asks for $100,000 of the $110,000
    left. The search also ranks drawing nothing."""
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    cfg = _household(drawn=40_000)
    cfg["borrow_to_invest_options"] = [{
        "id": "draw", "label": "Draw", "source": "heloc", "amount": 100_000,
        "target_account": "non_reg"}]
    explore("borrow_to_invest", cfg, "input.json", objective=MAX_NET_BENEFIT)
    assert {(run["mortgage"], round(run["line"]), round(run["invested"])) for run in runs} == {
        (_MORTGAGE, 40_000, 0), (_MORTGAGE, 140_000, 100_000)}


def test_the_continuous_search_draws_nothing_from_the_line(runs):
    """The search starts at a loan of 30% of the home's value, and doesn't move
    when the household already owes more (#637). This one owes 15%."""
    owed = 100_000
    cfg = _household()
    cfg["property"]["mortgage_balance"] = owed
    ScipyOptimizer(SimulationConfig.from_dict(cfg)).optimize(
        strategies=[STRATEGY_BALANCED], refinance_amortization_years=25)
    assert any(mortgage > owed + 1 for mortgage, _ in runs.debts)
    for run in runs:
        assert run["invested"] == pytest.approx(run["mortgage"] - owed, abs=0.01)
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
def test_the_execution_plan_shows_the_draw_of_the_ranked_plan(runs, fraction):
    """The report reads it from the plan: it simulates nothing itself (#226)."""
    cfg = _household()
    row = evaluate_overlay(cfg, _refinance(83_000, fraction), strategy_alloc=_BALANCED)
    page = HtmlReport([row], cfg).render()
    drawn = _really_drawn(83_000, fraction)
    shown = re.search(r"<td>Drawn From the Home-Equity Line</td><td>([^<]*)</td>", page)
    assert shown[1] == f"${drawn:,.0f}"
    assert runs.debts == [(_MORTGAGE + 83_000, pytest.approx(drawn, abs=0.01))]


def test_a_ranked_plan_says_what_it_draws_from_the_line():
    row = evaluate_overlay(_household(), _refinance(83_000, 0.5), strategy_alloc=_BALANCED)
    assert row["draw_fraction"] == 0.5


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


def _in_tranches(line, cash_out, house=None):
    """The home secures the old mortgage, the refinance and the room left on the
    line: $490,000. The line takes its part of it and the mortgage the rest."""
    cfg = _household()
    if cash_out:
        cfg = apply_overlay(cfg, _refinance(cash_out))
    cfg["property"] = apply_structure_overlay(cfg["property"], _split(line, house))
    return cfg


def _split(line, house=None):
    if house is None:
        house = min(_MORTGAGE, _MORTGAGE + _LINE - line)
    return {
        "id": "tranches", "label": "Tranches", "readvanceable": False,
        "tranches": [{"kind": "house"}, {"kind": "investment", "deductible": True},
                     {"kind": "line"}],
        "revolving_rate": 0.0545, "revolving_rate_type": "variable",
        "tranche_amounts": {"house": house, "line": line,
                            "investment": _MORTGAGE + _LINE - line - house}}


@pytest.mark.parametrize("cash_out, line, mortgage, drawn, invested", [
    (83_000, 50_000, 440_000, 0, 100_000),       # borrows $17,000 more than asked
    (83_000, 67_000, 423_000, 0, 83_000),
    (83_000, 100_000, 390_000, 33_000, 83_000),
    (83_000, 190_000, 300_000, 123_000, 83_000),  # $40,000 replaces old debt
    (0, 90_000, 400_000, 0, 60_000),
    (0, 150_000, 340_000, 0, 0),
    (0, 190_000, 300_000, 40_000, 0),
])
def test_a_structure_in_tranches_owes_what_it_borrowed(
        runs, cash_out, line, mortgage, drawn, invested):
    """The line lends what the mortgage doesn't cover, old debt first, and
    everything borrowed on top of the old debt is invested."""
    run_optimization(_in_tranches(line, cash_out), draw_fraction_options=[0.0],
                     include_year_by_year=False)
    assert runs
    for run in runs:
        assert run["mortgage"] == pytest.approx(mortgage, abs=0.01)
        assert run["line"] == pytest.approx(drawn, abs=0.01)
        assert run["invested"] == pytest.approx(invested, abs=0.01)
        assert run["invested"] == pytest.approx(
            run["mortgage"] + run["line"] - _MORTGAGE, abs=0.01)


@pytest.mark.parametrize("line, advance, line_draw, moved, deductible", [
    (50_000, 100_000, 0, 0, 100_000),
    (100_000, 50_000, 33_000, 0, 50_000),
    (190_000, 0, 83_000, 40_000, 0),
])
def test_a_ranked_split_keeps_its_option_apart_from_what_it_borrows(
        runs, monkeypatch, tmp_path, capsys, line, advance, line_draw, moved, deductible):
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    basis = {"id": "borrow", "label": "Borrow", "source": "declared", "cash_out": 83_000,
             "ltv": (_MORTGAGE + 83_000) / _HOME}
    rows = explore("mortgage_structure", _household(), objective=MAX_NET_BENEFIT, cells=[
        {"basis": basis, "structure": _split(line), "cfg": _in_tranches(line, 83_000),
         "refusal": None}])
    assert rows
    for row in rows:
        assert (row["structure_basis_id"], row["structure_basis_cash_out"]) == ("borrow", 83_000)
        assert (row["structure_advance"], row["structure_line_draw"],
                row["structure_debt_moved"], row["structure_deductible"]) == pytest.approx(
                    (advance, line_draw, moved, deductible))
    _print_structure_report_for_basis(rows)
    assert f"${advance:,.0f} as a mortgage advance, ${line_draw:,.0f} drawn from the line" in (
        capsys.readouterr().out)


def test_interest_on_old_debt_moved_to_the_line_is_not_deductible(runs):
    run_optimization(_in_tranches(190_000, 0), draw_fraction_options=[0.0],
                     include_year_by_year=False)
    assert runs
    for run in runs:
        assert run["line_trace"]["total_advances"] == pytest.approx(40_000)
        assert run["line_trace"]["investment_advances"] == 0


def test_the_deductible_part_of_the_mortgage_is_counted_once():
    """The structure's own exact interest replaces the traced one."""
    config = SimulationConfig.from_dict(_in_tranches(67_000, 83_000))
    first, *_ = _simulate(config, line_draw=config.line_draw(0.0)).run()
    assert config.deductible_mortgage_balance == 83_000
    assert first.advance_deductible_balance == pytest.approx(83_000)


@pytest.mark.parametrize("line, cash_out, borrowed", [
    (156_800, 0, 0),         # house 294,000 and investment 39,200: less than the old loan
    (0, 0, 150_000),         # investment 196,000, of which 46,000 is old debt
    (67_000, 83_000, 83_000),
])
def test_interest_is_deductible_only_on_what_was_borrowed_to_invest(line, cash_out, borrowed):
    """The investment tranche can also take over a part of the old home loan."""
    config = SimulationConfig.from_dict(_in_tranches(line, cash_out, house=294_000))
    first, *_ = _simulate(config, line_draw=config.line_draw(0.0)).run()
    assert first.advance_deductible_balance == pytest.approx(borrowed, abs=0.01)
    assert first.advance_deductible_interest == pytest.approx(
        borrowed * config.mortgage_rate, abs=0.01)


def test_a_split_that_puts_too_much_on_the_line_is_refused():
    """The home allows $423,150 of revolving credit. $250,000 is already drawn,
    and the line would take over $200,000 more."""
    prop = {"house_value": _HOME, "mortgage_balance": 200_000, "margin_available": 50_000,
            "heloc_opening_balance": 250_000, "heloc_opening_investment_portion": 0.0,
            "mortgage_rate": 0.05}
    split = {"id": "tranches", "label": "Tranches",
             "tranches": [{"kind": "house", "min_house_floor": 0}, {"kind": "line"}],
             "revolving_rate": 0.0545, "revolving_rate_type": "variable",
             "tranche_amounts": {"house": 0, "investment": 0, "line": 250_000}}
    with pytest.raises(ChargeLimitExceededError, match=r"\$500,000.*\$423,150"):
        apply_structure_overlay(prop, split)


@pytest.mark.parametrize("share, line", [(0.0, 0), (0.1, 49_000), (0.3, 83_000)])
def test_a_delay_costs_the_same_wherever_the_refinance_comes_from(share, line):
    """The household says how long the refinance waits to be invested. The line's
    part waits too. A separate draw from the room left doesn't."""
    cfg = apply_overlay(_household(), _refinance(83_000))
    cfg["property"] = apply_sourcing_overlay(cfg["property"], {
        "id": "split", "label": "Split", "revolving_share": share,
        "revolving_rate": 0.0545, "revolving_rate_type": "variable"})
    split = SimulationConfig.from_dict(cfg)
    assert split.refinance_line_draw == pytest.approx(line)
    late = dataclasses.replace(split, deployment_lag_months=6,
                               deployment_lag_parking_rate=0.0)
    # Two yearly parts: the second one waits a year, so half the money does.
    staggered = dataclasses.replace(split, deployment_schedule_years=2,
                                    deployment_schedule_parking_rate=0.0)
    for fraction in (0.0, 0.5):
        plan = _simulate(late, line_draw=late.line_draw(fraction))
        half_a_year = 83_000 * plan.return_model.return_for_year(0) / 2
        assert plan.deployment_lag_cost == pytest.approx(half_a_year, abs=0.01)
        plan = _simulate(staggered, line_draw=staggered.line_draw(fraction))
        assert plan.deployment_schedule_cost == pytest.approx(half_a_year, abs=0.01)


def test_a_second_refinance_is_an_error():
    """The first one's debt would stay, and its money would not be invested."""
    with pytest.raises(ValueError, match="already borrows \\$83,000"):
        apply_overlay(apply_overlay(_household(), _refinance(83_000)), _refinance(0))
    with pytest.raises(ValueError, match="already borrows \\$83,000"):
        apply_ltv_overlay(_refinanced(), 0.8, refinance_amortization_years=25)


def _simulate(config, **draw):
    return FamilySimulation(config, adapter=CanadaAdapter(config),
                            use_readvanceable=False, **draw)


def _refinanced(cash_out=83_000):
    return SimulationConfig.from_dict(apply_overlay(_household(), _refinance(cash_out)))


def test_a_refinance_without_a_stated_draw_is_an_error():
    with pytest.raises(ValueError, match="doesn't say what it draws from the line"):
        _simulate(_refinanced())


@pytest.mark.parametrize("draw", [-1, 67_001, 83_000 + 67_000])
def test_a_draw_that_does_not_fit_the_room_is_an_error(draw):
    with pytest.raises(ValueError, match="must be between"):
        _simulate(_refinanced(), line_draw=draw)


def test_a_draw_that_leaves_out_the_structure_part_is_an_error():
    config = SimulationConfig.from_dict(_in_tranches(100_000, 83_000))
    with pytest.raises(ValueError, match="must be between"):
        _simulate(config, line_draw=0.0)


def test_the_split_survives_a_saved_configuration():
    config = SimulationConfig.from_dict(_in_tranches(100_000, 83_000))
    again = SimulationConfig.from_dict(config.to_dict())
    assert (again.cash_out, again.refinance_line_draw) == (50_000, 33_000)


def test_the_deduction_timing_invests_only_what_it_owes(runs):
    """#701: it invested the largest refinance and left the mortgage as it was."""
    assert simulated_deduct_timing(_household()) is not None
    assert runs
    for run in runs:
        assert run["mortgage"] > _MORTGAGE + 1
        assert run["line"] == 0
        assert run["invested"] == pytest.approx(run["mortgage"] - _MORTGAGE, abs=0.01)


def _printed(capsys, amounts, advance, line_draw, moved, cash_out=83_000):
    row = {"structure_basis_id": "refi", "structure_basis_label": "Borrow",
           "structure_basis_cash_out": cash_out,
           "structure_basis_ltv": (_MORTGAGE + cash_out) / _HOME,
           "structure_id": "tranches", "structure_label": "Tranches",
           "structure_revolving_share": None, "structure_readvanceable": False,
           "structure_tranche_amounts": dict(zip(("house", "investment", "line"), amounts)),
           "structure_advance": advance, "structure_line_draw": line_draw,
           "structure_debt_moved": moved, "structure_deductible": advance,
           "income_scenario_id": "stay", "income_scenario_label": "Stay",
           "strategy": "Balanced", "deduct_later": False, "draw_fraction": 0.0,
           "net_benefit": 1.0, "objective_score": 1.0, "future_value": 1.0, "total_debt": 0.0}
    _print_structure_report_for_basis([row])
    return capsys.readouterr().out


def test_the_report_says_what_a_split_really_borrows(capsys):
    printed = _printed(capsys, (340_000, 100_000, 50_000), 100_000, 0, 0)
    assert "$100,000 as a mortgage advance, $0 drawn from the line" in printed
    assert "deductible on $100,000 of the investment tranche" in printed
    assert "really borrows $100,000, and the refinance option $83,000" in printed
    assert "old debt moves" not in printed


def test_the_report_says_what_old_debt_moves_to_the_line(capsys):
    printed = _printed(capsys, (300_000, 0, 190_000), 0, 83_000, 40_000)
    assert "$83,000 drawn from the line" in printed
    assert "$40,000 of old debt moves from the mortgage to the line" in printed
    assert "really borrows" not in printed


def test_the_report_does_not_say_that_a_split_leaves_the_debt_as_it_is(capsys):
    printed = _printed(capsys, (340_000, 60_000, 90_000), 60_000, 0, 0, cash_out=0)
    assert "isolates structure from leverage" not in printed
    assert "really borrows $60,000, and the refinance option $0" in printed
