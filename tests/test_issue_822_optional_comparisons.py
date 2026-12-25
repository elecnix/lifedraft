"""Issue #822: the comparison of rates, the runway for each shock date and the timing of the
RRSP deduction use the plan that the main ranking would put first.

They run on the savers of ``_issue_819_household``, who can't borrow more on their home, or
have none. The plan with the best net benefit leaves bills unpaid, and another one pays.
Made-up plans and scores cover what those households can't show.
"""
import datetime
import json
import re
import sys

import pytest

import input_contract
import optimize
import output_paths
from _issue_819_household import (
    couple_saving_in_a_tfsa_or_an_fhsa, savers_with_a_fully_mortgaged_home)
from objective import MAX_NET_BENEFIT, MIN_AFTER_TAX_ESTATE
from ranking import format_score

_LEAVE_LESS = MIN_AFTER_TAX_ESTATE.name
_BASIS = f"Ranked by {_LEAVE_LESS}: a higher score is better."


@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    """What the real command prints for a household."""
    def run(doc, *flags):
        source = tmp_path / "input.json"
        source.write_text(json.dumps(doc), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["family-optimize", "--input", str(source), *flags])
        monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
        optimize.main()
        return capsys.readouterr().out
    return run


@pytest.fixture
def optimized(monkeypatch):
    """The engine's plans for each rate or date, recorded as they are made."""
    made, real = [], optimize.run_optimization

    def run(*args, **kwargs):
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(optimize, "run_optimization", run)
    return made


def _expected(plans):
    """The best plan that pays everything. The best net benefit must leave bills unpaid,
    or the case shows nothing."""
    assert max(plans, key=lambda r: r["net_benefit"])["ruined"]
    return max((r for r in plans if not r["ruined"]), key=lambda r: r["objective_score"])


# ── --compare-rates ──────────────────────────────────────────────────────────

_RATE_ROW = r"^  (?:Renew at|[35]-year).*%.*%.*%.*$"


def _amounts(row):
    return [part.strip() for part in re.findall(r"\$ *(-?[\d,]+)", row)]


def test_each_rate_shows_the_plan_that_pays(command, optimized):
    printed = command(savers_with_a_fully_mortgaged_home(), "--compare-rates")
    rows = re.findall(_RATE_ROW, printed, flags=re.MULTILINE)
    assert len(rows) == len(optimized) == 3
    expected = sorted((_expected(plans)["net_benefit"] for plans in optimized), reverse=True)
    assert [_amounts(row)[0] for row in rows] == [f"{net:,.0f}" for net in expected]
    assert "Ranked by" not in printed
    assert "Score" not in printed


def test_the_rates_follow_the_household_s_objective(command, optimized):
    printed = command(savers_with_a_fully_mortgaged_home(), "--compare-rates",
                      "--objective", _LEAVE_LESS)
    assert {r["objective_name"] for plans in optimized for r in plans} == {_LEAVE_LESS}
    rows = re.findall(_RATE_ROW, printed, flags=re.MULTILINE)
    expected = sorted((_expected(plans)["objective_score"] for plans in optimized), reverse=True)
    assert [row.replace("★", "").split()[-1] for row in rows] == [format_score(s) for s in expected]
    assert printed.count(_BASIS) == 1
    best = printed.split("Best rate option:", 1)[1].splitlines()[0]
    assert best.endswith(f"→ Score {format_score(expected[0])}")


def _rate(label, net_benefit, unpaid=0.0, score=None, objective=MAX_NET_BENEFIT):
    """A made-up best plan for one rate."""
    return {"anchor_name": label, "anchor_label": label, "mortgage_rate": 0.04,
            "after_tax_heloc_cost": 0.02, "net_spread": 0.01, "total_debt": 0.0,
            "net_benefit": net_benefit, "objective_name": objective.name,
            "objective_score": net_benefit if score is None else score,
            "exhausted": False, "ruined": unpaid > 0, "solvency": {"uncovered_shortfall": unpaid}}


def _recommended(capsys, rates):
    """The label of each row, those with a star, and the recommended one."""
    optimize.print_rate_comparison(rates)
    printed = capsys.readouterr().out
    rows = re.findall(r"^  (Fixed|Variable) .*$", printed, flags=re.MULTILINE)
    starred = re.findall(r"^  (Fixed|Variable) .*★$", printed, flags=re.MULTILINE)
    return rows, starred, re.search(r"Best rate option: (\w+)", printed)[1]


def test_the_recommended_rate_is_the_first_row(capsys):
    assert _recommended(capsys, [_rate("Fixed", 900.0, unpaid=3_000.0), _rate("Variable", 500.0)]
                        ) == (["Variable", "Fixed"], ["Variable"], "Variable")


def test_the_recommended_rate_follows_the_household_s_objective(capsys):
    assert _recommended(capsys, [
        _rate("Fixed", 900.0, score=-900.0, objective=MIN_AFTER_TAX_ESTATE),
        _rate("Variable", 500.0, score=-500.0, objective=MIN_AFTER_TAX_ESTATE)]
                        ) == (["Variable", "Fixed"], ["Variable"], "Variable")


# ── --runway-sweep ───────────────────────────────────────────────────────────

def test_the_runway_is_the_one_of_the_plan_that_pays(optimized):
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
        found = plan["runway"]
        return (found["engaged"], found["runway_months"], found["survives_horizon_months"])

    best = _expected(plans)
    assert runway(best) != runway(max(plans, key=lambda r: r["net_benefit"]))
    assert (point.engaged, point.runway_months, point.survives_horizon_months) == runway(best)


# ── when to deduct the RRSP contributions ────────────────────────────────────

@pytest.fixture
def timing(command, monkeypatch):
    """The lines that the real command prints on the timing, for made-up scores.

    ``scores`` gives, for a strategy, its score when the deduction is taken now, then later,
    and the timings that fail: "now" leaves bills unpaid, "short now" runs short. The other
    strategies can't pay with either. Under another objective, the net benefit is the
    opposite of the score, so a mix-up between them shows."""
    real = optimize.evaluate_strategy_with_simulation

    def lines(scores, *flags):
        def evaluate(*args, name, deduct_later=False, include_year_by_year=True, **kwargs):
            row = real(*args, name=name, deduct_later=deduct_later,
                       include_year_by_year=include_year_by_year, **kwargs)
            if include_year_by_year:   # a plan of one of the tables, not of this comparison
                return row
            now, later, *fails = scores.get(name, (0.0, 0.0, "now", "later"))
            when, score = ("later", later) if deduct_later else ("now", now)
            same = kwargs["objective"].name == MAX_NET_BENEFIT.name
            return {**row, "net_benefit": score if same else -score, "objective_score": score,
                    "exhausted": f"short {when}" in fails, "ruined": when in fails,
                    "solvency": {"uncovered_shortfall": 100.0 if when in fails else 0.0}}

        monkeypatch.setattr(optimize, "evaluate_strategy_with_simulation", evaluate)
        doc = couple_saving_in_a_tfsa_or_an_fhsa()
        doc["people"][0]["room"]["rrsp"]["contribution_room"] = 1_000
        printed = command(doc, *flags).split("RRSP DEDUCTION TIMING", 1)[1]
        return printed.split("\n\n", 1)[0]
    return lines


def test_the_timing_is_about_a_strategy_that_pays(timing):
    printed = timing({"fhsa": (900.0, 950.0, "now", "later"), "tfsa": (500.0, 400.0)})
    assert "[tfsa]" in printed
    assert re.search(r"Advantage of deduct now: +\$100$", printed, flags=re.MULTILINE)


@pytest.mark.parametrize("scores, paid, failed", [
    ((500.0, 600.0, "later"), "now", "later"),
    ((600.0, 500.0, "short now"), "later", "now")], ids=["later unpaid", "now runs short"])
def test_a_timing_that_fails_has_no_advantage(timing, scores, paid, failed):
    printed = timing({"tfsa": scores})
    assert "[tfsa]" in printed
    assert re.search(rf"Deduct {paid}: +\$500$", printed, flags=re.MULTILINE)
    assert re.search(rf"Deduct {failed}: +runs short or leaves bills unpaid$", printed, flags=re.MULTILINE)
    assert printed.count("With this strategy, deducting") == 1
    assert f"With this strategy, deducting {failed} isn't affordable." in printed
    assert "Advantage" not in printed
    assert "600" not in printed


def test_a_neutral_strategy_gives_way_only_to_one_that_pays_with_both_timings(timing):
    printed = timing({"tfsa": (500.0, 500.0), "no_readvance": (200.0, 250.0),
                      "fhsa": (100.0, 400.0, "later")})
    assert "[no_readvance]" in printed
    assert re.search(r"Advantage of deduct later: +\$50$", printed, flags=re.MULTILINE)


def test_a_difference_of_less_than_a_dollar_is_neutral(timing):
    printed = timing({"tfsa": (500.0, 500.3)})
    assert "Deduct timing is neutral for this strategy." in printed
    assert "Advantage" not in printed


def test_no_strategy_pays_with_either_timing(timing):
    printed = timing({"tfsa": (500.0, 500.0, "now", "later")})
    assert ("No strategy tried here pays with either timing. The ranking below can include "
            "other plans that pay.") in printed
    assert "neutral" not in printed
    assert "Advantage" not in printed
    assert "$500" not in printed


def test_the_timing_shows_a_score_without_a_dollar_sign(timing):
    """A difference of less than 1 counts when the objective isn't in dollars."""
    printed = timing({"tfsa": (0.5, 0.75), "no_readvance": (0.0, 0.7)}, "--objective", _LEAVE_LESS)
    assert "[tfsa]" in printed
    assert printed.count(_BASIS) == 1
    assert re.search(r"Deduct now: +0\.50$", printed, flags=re.MULTILINE)
    assert re.search(r"Advantage of deduct later: +0\.25$", printed, flags=re.MULTILINE)
    assert "$" not in printed.split("\n", 1)[1]
