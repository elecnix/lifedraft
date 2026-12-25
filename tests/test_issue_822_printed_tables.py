"""Issue #822: the tables that ``family-optimize`` prints for each refinance level, mortgage
structure, way to pay for a property and amount borrowed show the plan that the main ranking
would put first in that group.

Most cases use the engine's own plans for ``savers_with_a_home``: without borrowing, the plan
with the best net benefit leaves bills unpaid, and another one pays them. The others use
made-up plans, for what that couple can't show.
"""
import functools
import re

import pytest

import input_contract
import optimize
import output_plugins
from _issue_819_household import savers_with_a_home
from objective import MAX_NET_BENEFIT, MAX_PROBABILITY_SUCCESS, MIN_AFTER_TAX_ESTATE
from ranking import format_score

_BASIS = f"Ranked by {MIN_AFTER_TAX_ESTATE.name}: a higher score is better."


@functools.lru_cache(maxsize=None)
def _explored(dimension, objective_name=MAX_NET_BENEFIT.name):
    objective = {o.name: o for o in (MAX_NET_BENEFIT, MIN_AFTER_TAX_ESTATE)}[objective_name]
    cfg = input_contract.to_internal_config(savers_with_a_home())
    return [r for r in optimize.explore(dimension, cfg, objective=objective)
            if not r.get("refinance_refused")]


def _expected(plans):
    """The best plan that pays everything. The best net benefit must leave bills unpaid,
    or the case shows nothing."""
    assert max(plans, key=lambda r: r["net_benefit"])["ruined"]
    return max((r for r in plans if not r["ruined"]), key=lambda r: r["objective_score"])


def _printed(capsys, report, plans):
    report(plans)
    return capsys.readouterr().out


def _line(printed, pattern):
    return re.search(pattern, printed, flags=re.MULTILINE)


def _without_refinance():
    return [r for r in _explored("ltv") if r["refinance_declared_label"] == "No refinance"]


# ── each refinance level ─────────────────────────────────────────────────────

_LEVEL = r"^ +\d+%  \$ +0  (\w+) .*★ No refinance$"


def test_a_refinance_level_shows_the_plan_that_pays(capsys):
    best = _expected(_without_refinance())
    printed = _printed(capsys, output_plugins._print_ltv_exploration, _explored("ltv"))
    assert _line(printed, _LEVEL)[1] == best["strategy"]
    assert "Ranked by" not in printed
    assert "Score" not in printed


def test_a_refinance_level_follows_the_household_s_objective(capsys):
    plans = _explored("ltv", MIN_AFTER_TAX_ESTATE.name)
    best = _expected([r for r in plans if r["refinance_declared_label"] == "No refinance"])
    printed = _printed(capsys, output_plugins._print_ltv_exploration, plans)
    row = _line(printed, _LEVEL)
    assert row[1] == best["strategy"]
    above = printed[:row.start()]
    assert above.count(_BASIS) == 1
    assert "Score" in above
    assert format_score(best["objective_score"]) in row[0]


def _tied(plans):
    """The engine's plans that pay, with equal made-up scores, the lowest net benefit first.
    The last one is the plan to show."""
    tied = {"objective_score": 1.0, "objective_name": MAX_PROBABILITY_SUCCESS.name}
    plans = sorted(({**r, **tied} for r in plans if not r["ruined"]),
                   key=lambda r: r["net_benefit"])
    assert plans[0]["net_benefit"] < plans[-1]["net_benefit"]
    return plans


def test_a_refinance_level_breaks_a_tie_as_the_main_ranking_does(capsys):
    plans = _tied(_without_refinance())
    printed = _printed(capsys, output_plugins._print_ltv_exploration, plans)
    assert _line(printed, _LEVEL)[1] == plans[-1]["strategy"]


# ── each mortgage structure ──────────────────────────────────────────────────

_ALL_MORTGAGE = r"^  \d +All mortgage +(\w+) .*$"


def test_a_structure_shows_the_plan_that_pays(capsys):
    plans = _explored("mortgage_structure")
    best = _expected([r for r in plans if r["structure_id"] == "all_mortgage"])
    printed = _printed(capsys, output_plugins._print_structure_report, plans)
    row = _line(printed, _ALL_MORTGAGE)
    assert row[1] == best["strategy"]
    assert "RUIN" not in row[0]
    assert "Ranked by" not in printed
    assert "Score" not in printed


def test_a_structure_follows_the_household_s_objective(capsys):
    plans = _explored("mortgage_structure", MIN_AFTER_TAX_ESTATE.name)
    best = _expected([r for r in plans if r["structure_id"] == "all_mortgage"])
    printed = _printed(capsys, output_plugins._print_structure_report, plans)
    row = _line(printed, _ALL_MORTGAGE)
    assert row[1] == best["strategy"]
    above = printed[:row.start()]
    assert above.count(_BASIS) == 1
    assert "Score" in above
    assert row[0].split()[-1] == format_score(best["objective_score"])


def _structure(name, job, net_benefit, unpaid=0.0, **more):
    """A made-up plan for one structure and one job choice. Its score is its net benefit,
    unless ``more`` gives another one."""
    return {
        "structure_id": name, "structure_label": name, "income_scenario_id": job,
        "income_scenario_label": job, "strategy": "balanced", "deduct_later": False,
        "net_benefit": net_benefit, "objective_score": net_benefit, "exhausted": False,
        "ruined": unpaid > 0,
        "solvency": {"engaged": True, "ruined": unpaid > 0, "uncovered_shortfall": unpaid,
                     "first_ruin_year": 2 if unpaid else None}, **more}


def test_a_structure_that_leaves_bills_unpaid_comes_after_one_that_pays(capsys):
    printed = _printed(capsys, output_plugins._print_structure_report, [
        _structure("Fixed", "Stay", 900.0), _structure("Line", "Stay", 500.0),
        _structure("Fixed", "Job loss", 800.0, unpaid=3_000.0),
        _structure("Line", "Job loss", 400.0)])
    job_loss = printed.split("Under 'Job loss':", 1)[1]
    assert re.findall(r"^  \d +(Fixed|Line) ", job_loss, flags=re.MULTILINE) == ["Line", "Fixed"]
    assert "Best STRUCTURE changes under 'Job loss': 'Line' wins here" in job_loss


def test_the_structures_are_ordered_by_the_household_s_objective(capsys):
    named = {"objective_name": MIN_AFTER_TAX_ESTATE.name}
    printed = _printed(capsys, output_plugins._print_structure_report, [
        _structure("Fixed", "Stay", 900.0, **named, objective_score=-900.0),
        _structure("Line", "Stay", 500.0, **named, objective_score=-500.0)])
    assert re.findall(r"^  \d +(Fixed|Line) ", printed, flags=re.MULTILINE) == ["Line", "Fixed"]


def test_a_ruined_structure_shows_no_score(capsys):
    """That table hides the amount of a ruined plan, and the score can be that amount."""
    named = {"objective_name": MIN_AFTER_TAX_ESTATE.name}
    printed = _printed(capsys, output_plugins._print_structure_report, [
        _structure("Fixed", "Stay", 900.0, **named),
        _structure("Line", "Stay", 500.0, unpaid=3_000.0, **named)])
    assert _line(printed, r"^  1 +Fixed .*$")[0].split()[-1] == "900.00"
    ruined = _line(printed, r"^  2 +Line .*$")[0]
    assert "RUIN" in ruined
    assert ruined.split()[-1] == "—"


def test_a_ruined_split_in_tranches_says_that_its_amount_is_not_achievable(capsys):
    printed = _printed(capsys, output_plugins._print_structure_report, [
        _structure("Tranches", "Stay", 7_500_000.0, unpaid=3_000.0, structure_tranche_amounts={
            "house": 600_000, "investment": 60_000, "line": 60_000}, structure_advance=60_000,
            structure_line_draw=0, structure_debt_moved=0, structure_deductible=60_000)])
    split = printed.split("OPTIMAL 3-TRANCHE SPLIT", 1)[1]
    amount, = (line for line in split.splitlines() if "7,500,000" in line)
    assert "RUIN (yr 2)" in amount
    assert "NOT ACHIEVABLE" in amount


# ── each way to pay for a property, and each amount borrowed ─────────────────

def _funding(name, strategy, net_benefit, score, unpaid=0.0, objective=MAX_NET_BENEFIT):
    """A made-up plan for one way to pay for a property."""
    return {
        "property_funding_id": name, "property_funding_label": name, "strategy": strategy,
        "net_benefit": net_benefit, "objective_score": score, "objective_name": objective.name,
        "exhausted": False, "ruined": unpaid > 0, "solvency": {"uncovered_shortfall": unpaid}}


def test_a_way_to_pay_for_a_property_shows_the_plan_that_pays(capsys):
    printed = _printed(capsys, output_plugins._print_property_funding_report, [
        _funding("Cash", "tfsa", 500_000.0, 500_000.0),
        _funding("Cash", "fhsa", 900_000.0, 900_000.0, unpaid=3_000.0)])
    assert _line(printed, r"^  1 +Cash +(\w+) ")[1] == "tfsa"
    assert "Score" not in printed


def test_a_way_to_pay_for_a_property_shows_the_score_that_ordered_it(capsys):
    printed = _printed(capsys, output_plugins._print_property_funding_report, [
        _funding("Cash", "tfsa", 500_000.0, -500_000.0, objective=MIN_AFTER_TAX_ESTATE),
        _funding("Mortgage", "tfsa", 900_000.0, -900_000.0, objective=MIN_AFTER_TAX_ESTATE)])
    row = _line(printed, r"^  1 +Cash .*$")
    assert "Score" in printed[:row.start()]
    assert row[0].split()[-1] == "-500,000.00"


def test_a_way_to_pay_for_a_property_breaks_a_tie_as_the_main_ranking_does(capsys):
    """Equal scores leave the higher net benefit first."""
    printed = _printed(capsys, output_plugins._print_property_funding_report, [
        _funding("Cash", "rrsp", 100_000.0, 1.0, objective=MAX_PROBABILITY_SUCCESS),
        _funding("Cash", "tfsa", 200_000.0, 1.0, objective=MAX_PROBABILITY_SUCCESS)])
    assert _line(printed, r"^  1 +Cash +(\w+) ")[1] == "tfsa"


def test_an_amount_borrowed_to_invest_shows_the_plan_that_pays(capsys):
    plans = _explored("borrow_to_invest")
    best = _expected([r for r in plans if r["borrow_to_invest_id"] == "no_draw"])
    printed = _printed(capsys, output_plugins._print_borrow_to_invest_report, plans)
    assert _line(printed, r"^  \d +No draw \(baseline\) +— +(\w+) ")[1] == best["strategy"]


def test_an_amount_borrowed_to_invest_breaks_a_tie_as_the_main_ranking_does(capsys):
    plans = _tied(r for r in _explored("borrow_to_invest")
                  if r["borrow_to_invest_id"] == "no_draw")
    printed = _printed(capsys, output_plugins._print_borrow_to_invest_report, plans)
    assert _line(printed, r"^  1 +No draw \(baseline\) +— +(\w+) ")[1] == plans[-1]["strategy"]


@pytest.mark.parametrize("report, plans", [
    pytest.param(output_plugins._print_property_funding_report,
                 lambda: [_funding("Cash", "tfsa", 500_000.0, 500_000.0)], id="ways to pay"),
    pytest.param(output_plugins._print_borrow_to_invest_report,
                 lambda: _explored("borrow_to_invest"), id="amounts to borrow")])
def test_the_line_under_the_table_gives_the_order_of_the_plans(capsys, report, plans):
    printed = " ".join(_printed(capsys, report, plans()).split())
    assert ("Ordered by the objective, but plans that run short come after the others, and plans "
            "with known unpaid bills come last, the smallest total first.") in printed
