"""Issue #692: no table recommends a plan whose retirement withdrawals run short when
another plan holds up.

These cases use the engine's own plans for the savers of ``_issue_819_household``. The plan
with the best net benefit leaves bills unpaid there. Here it runs short instead, which those
one-year households can't show by themselves. The summaries of ``compare-scenarios`` have
their own cases, in ``test_issue_822_compare_summaries.py``.
"""
import datetime
import re

import pytest

import input_contract
import optimize
import output_plugins
from _issue_819_household import (
    couple_saving_in_a_tfsa_or_an_fhsa, savers_with_a_fully_mortgaged_home, savers_with_a_home)
from objective import MAX_NET_BENEFIT


def _short(plan):
    """The same plan, except that it runs short where it left bills unpaid."""
    if not plan["ruined"]:
        return plan
    return {**plan, "ruined": False, "exhausted": True,
            "solvency": {**plan["solvency"], "ruined": False, "uncovered_shortfall": 0.0}}


def _expected(plans):
    """The best plan that holds up. The best net benefit must run short, or the case
    shows nothing."""
    assert max(plans, key=lambda r: r["net_benefit"])["exhausted"]
    return max((r for r in plans if not r["exhausted"]), key=lambda r: r["net_benefit"])


def _explored(dimension, doc):
    cfg = input_contract.to_internal_config(doc)
    return [_short(r) for r in optimize.explore(dimension, cfg, objective=MAX_NET_BENEFIT)
            if not r.get("refinance_refused")]


@pytest.fixture
def optimized(monkeypatch):
    """The engine's plans for each rate or date, recorded once they run short."""
    made, real = [], optimize.run_optimization

    def run(*args, **kwargs):
        made.append([_short(r) for r in real(*args, **kwargs)])
        return made[-1]

    monkeypatch.setattr(optimize, "run_optimization", run)
    return made


def _strategy(printed, row):
    return re.search(row, printed, flags=re.MULTILINE)[1]


def test_each_rate_keeps_a_plan_that_holds_up(optimized):
    cfg = input_contract.to_internal_config(savers_with_a_fully_mortgaged_home())
    kept = optimize.run_rate_comparison(cfg, "input.json", optimize.discover_rate_anchors(cfg))
    assert len(kept) == len(optimized) > 1
    assert [r["strategy"] for r in kept] == [_expected(plans)["strategy"] for plans in optimized]


def test_the_recommended_rate_holds_up(capsys):
    def rate(label, net_benefit, exhausted):
        return {"anchor_label": label, "net_benefit": net_benefit, "objective_score": net_benefit,
                "objective_name": MAX_NET_BENEFIT.name, "exhausted": exhausted, "ruined": False}

    optimize.print_rate_comparison([rate("Fixed", 900.0, True), rate("Variable", 500.0, False)])
    printed = capsys.readouterr().out
    assert _strategy(printed, r"^  (\w+) .*★$") == "Variable"
    assert _strategy(printed, r"Best rate option: (\w+)") == "Variable"


def test_the_runway_is_the_one_of_a_plan_that_holds_up(optimized):
    doc = couple_saving_in_a_tfsa_or_an_fhsa()
    job = doc["people"][1]["incomes"][0]
    doc["decisions"]["income"] = [{"id": "cut", "label": "Small pay cut", "overrides": [
        {"income_id": job["id"], "kind": "employment", "amount": 36_000,
         "from": "2026-10-01", "to": None}]}]
    point, = optimize.run_runway_sweep(
        input_contract.to_internal_config(doc), [datetime.date(2026, 10, 1)],
        objective=MAX_NET_BENEFIT)
    plans, = optimized

    def runway(plan):
        return plan["runway"]["runway_months"], plan["runway"]["survives_horizon_months"]

    best = _expected(plans)
    assert runway(best) != runway(max(plans, key=lambda r: r["net_benefit"]))
    assert (point.runway_months, point.survives_horizon_months) == runway(best)


def test_each_job_choice_is_recommended_a_plan_that_holds_up(capsys):
    doc = couple_saving_in_a_tfsa_or_an_fhsa()
    doc["decisions"]["income"] = [{"id": "stay", "label": "Stay", "overrides": []},
                                  {"id": "move", "label": "Move", "overrides": []}]
    plans = _explored("income_scenario", doc)
    output_plugins._print_income_scenario_report(plans)
    printed = capsys.readouterr().out
    for job in ("Stay", "Move"):
        best = _expected([r for r in plans if r["income_scenario_label"] == job])
        assert _strategy(printed, rf"^  {job} +([a-z_]+)") == best["strategy"]


@pytest.mark.parametrize("dimension, field, value, report, row", [
    pytest.param("ltv", "refinance_declared_label", "No refinance",
                 output_plugins._print_ltv_exploration, r"^ +\d+%  \$ +0  (\w+) .*★ No refinance$",
                 id="refinance level"),
    pytest.param("mortgage_structure", "structure_id", "all_mortgage",
                 output_plugins._print_structure_report, r"^  \d +All mortgage +(\w+) ",
                 id="mortgage structure"),
    pytest.param("borrow_to_invest", "borrow_to_invest_id", "no_draw",
                 output_plugins._print_borrow_to_invest_report,
                 r"^  \d +No draw \(baseline\) +— +(\w+) ", id="amount to borrow")])
def test_a_table_shows_a_plan_that_holds_up(capsys, dimension, field, value, report, row):
    plans = _explored(dimension, savers_with_a_home())
    report(plans)
    best = _expected([r for r in plans if r[field] == value])
    assert _strategy(capsys.readouterr().out, row) == best["strategy"]


def test_a_way_to_pay_for_a_property_shows_a_plan_that_holds_up(capsys):
    def funding(strategy, net_benefit, exhausted):
        return {"property_funding_id": "cash", "property_funding_label": "Cash",
                "strategy": strategy, "net_benefit": net_benefit, "objective_score": net_benefit,
                "objective_name": MAX_NET_BENEFIT.name, "exhausted": exhausted, "ruined": False,
                "solvency": {"uncovered_shortfall": 0.0}}

    output_plugins._print_property_funding_report(
        [funding("tfsa", 500_000.0, False), funding("fhsa", 900_000.0, True)])
    assert _strategy(capsys.readouterr().out, r"^  1 +Cash +(\w+) ") == "tfsa"
