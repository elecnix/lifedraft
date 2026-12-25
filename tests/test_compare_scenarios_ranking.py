"""``compare-scenarios`` ranks by the household's objective (related: issue #479).

Every test drives ``simulate.main()`` on a contract document and reads what the
command printed and exported, so the rows are the engine's own.

The household is the shipped ``minimal-two-adult`` example without its children,
which keeps the grid at 16 to 30 candidates, and each document projects only as
far as the behaviour it shows. All figures are fabricated round numbers (DP#4,
DP#15).
"""
import contextlib
import copy
import csv
import html
import io
import json
import logging
import math
import os
import re
import subprocess
import sys
from collections import Counter
from types import SimpleNamespace

import pytest

import input_contract
import output_paths
import simulate
from countries.canada.rate_model import build_rate_path
from objective import OBJECTIVES, objective_cfg
from return_model import ReturnModel
from scenario_discovery import discover_anchors
from scenario_overlay import apply_ltv_overlay
from scipy_optimizer import ScipyOptimizer
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from trajectory_invariants import InvariantBreachedError, Violation

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")

# Documents, as ``_doc`` options. Each one makes net benefit the wrong answer.
_INCOME = "max_after_tax_income"
# Retiring at 60 delivers the most retirement income; working longest leaves
# the largest net benefit.
_INCOME_FIRST = {"until_age": 62, "spending": 150_000, "objective": _INCOME}
# Plans that retire early score the most retirement income and then run short of
# it; the plans that retire at 65 or later never do.
_SHORT_WINNER = {"until_age": 88, "spending": 180_000, "objective": _INCOME}
# With a home-equity line and no declared objective, some plans that run short
# keep a larger net benefit than plans that do not.
_SHORT_AMONG_FUNDED = {"until_age": 85, "spending": 190_000, "heloc": True}
# No plan funds this: every one leaves obligations unpaid, and only some also
# run short of retirement spending.
_ALL_RUINED = {"until_age": 88, "spending": 240_000}
# With a home-equity line, the best net benefit borrows to invest.
_LEVERED = {"until_age": 56, "heloc": True}


def _doc(*, until_age=62, spending=90_000, objective=None, heloc=False, mortgage=None,
         obligations=True, returns=None, heloc_drawn=None, refinance=True,
         bill=None):
    with open(_EXAMPLE) as f:
        doc = copy.deepcopy(json.load(f))
    adults = {"p1", "p2"}
    doc["people"] = [p for p in doc["people"] if p["id"] in adults]
    for person in doc["people"]:
        person["relationships"] = [
            r for r in person["relationships"] if r["person"] in adults]
    doc["accounts"] = [a for a in doc["accounts"] if a["kind"] != "resp"]
    doc["assumptions"]["mortality"] = [
        m for m in doc["assumptions"]["mortality"] if m["person"] in adults]
    del doc["gifts"]
    doc["sensitivity"] = {"presets": {}, "sweeps": {}}
    if not heloc:
        doc["liabilities"] = [x for x in doc["liabilities"] if x["kind"] != "heloc"]
    if mortgage is not None:
        main, = (x for x in doc["liabilities"] if x["kind"] == "mortgage")
        main["balance"]["amount"] = mortgage
    doc["assumptions"]["retirement"]["spending_target"] = spending
    decisions = doc["decisions"]
    decisions["horizon"]["until_age"] = until_age
    decisions["income"] = decisions["income"][:1]
    choices = decisions["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = choices["refinance_options"][:1]
    if heloc_drawn is not None:
        line, = (x for x in doc["liabilities"] if x["kind"] == "heloc")
        line["limit"], line["balance"]["amount"] = heloc_drawn + 50_000, heloc_drawn
    if returns is not None:
        doc["assumptions"]["return_model"] = json.loads(returns)
    if not refinance:
        choices["refinance_options"] = []
    if not obligations:
        del doc["household_budget"]
    if objective is not None:
        decisions["objective"] = objective
    if bill is not None:
        doc["cash_flows"] = [{
            "id": "bill_a", "owner": None, "date": "2030-03-01", "amount": -bill,
            "tax_treatment": "tax_free", "description": "round test amount"}]
    return doc


@pytest.fixture(scope="module")
def compare(tmp_path_factory):
    """Run ``compare-scenarios`` in-process, once per distinct household and
    flags: its output is read-only here.

    A winner that borrows to invest launches 1,500 Monte Carlo simulations on
    its own. Only whether it does is under test, so unless ``--mc`` asks for
    paths the launch is recorded instead of run."""
    runs = {}

    def run(*flags, html=False, **doc_options):
        key = (flags, html, tuple(sorted(doc_options.items())))
        if key in runs:
            return runs[key]
        out = tmp_path_factory.mktemp("compare")
        doc = _doc(**doc_options)
        source = out / "input.json"
        source.write_text(json.dumps(doc))
        argv = ["compare-scenarios", "--input", str(source),
                "--json", str(out / "r.json"), "--csv", "r.csv",
                "--top-n", "200", *flags]
        if html:
            argv += ["--html", str(out / "r.html")]
        printed = io.StringIO()
        launches = []

        def record(*plans, **options):
            launches.append(options["n_paths"])
            return [{"label": "recorded", "p10": 1.0, "p50": 2.0, "p90": 3.0,
                     "p_loss": 0.0}]

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", argv)
            patch.setattr(output_paths, "CACHE_DIR", str(out))
            if "--mc" not in flags:
                patch.setattr(simulate, "run_monte_carlo", record)
            logging.disable(logging.WARNING)
            try:
                with contextlib.redirect_stdout(printed):
                    simulate.main()
            finally:
                logging.disable(logging.NOTSET)
        with open(out / "r.csv", newline="") as f:
            table = list(csv.DictReader(f))
        with open(out / "r_year_by_year.csv", newline="") as f:
            years = list(csv.DictReader(f))
        runs[key] = SimpleNamespace(
            doc=doc, launches=launches, printed=printed.getvalue(), csv=table, years=years,
            json=json.loads((out / "r.json").read_text()),
            html=(out / "r.html").read_text(encoding="utf-8") if html else None)
        return runs[key]

    return run


def _score_from_exported_years(objective_name, row):
    """The objective applied to the per-year series the command exported: the
    score the row should have been ranked by, whatever the row claims."""
    years = [SimpleNamespace(**year) for year in row["year_by_year"]]
    return OBJECTIVES[objective_name].evaluate(years, {})


def _shows(condition, what):
    """A document only tests a reversal it contains. When an engine change moves
    the scores so that it no longer does, the test must stop, not pass."""
    assert condition, (
        f"this household no longer shows {what}; pick one that does (see the "
        f"documents at the top of this file)")


def _section(printed, title, rule="=" * 100):
    """One ``====``-ruled section of the console report."""
    assert title in printed, f"no {title!r} section printed"
    return printed.split(title, 1)[1].split(rule + "\n", 1)[1].split(rule)[0]


# ── (a) the declared objective decides the order ────────────────────────────

def test_declared_objective_orders_every_export(compare):
    run = compare(**_INCOME_FIRST)
    rows = run.json["results"]
    scores = [_score_from_exported_years(_INCOME, r) for r in rows]
    best = rows[scores.index(max(scores))]
    by_net_benefit = max(rows, key=lambda r: r["net_benefit"])
    _shows(_score_from_exported_years(_INCOME, by_net_benefit) < max(scores),
           "an income winner other than the net-benefit winner")

    assert rows[0]["label"] == best["label"]
    assert scores == sorted(scores, reverse=True)
    assert [r["label"] for r in run.csv] == [r["label"] for r in rows]
    assert {y["scenario_label"] for y in run.years} == {best["label"]}
    assert run.json["year_by_year"] == rows[0]["year_by_year"]


def test_the_html_report_follows_the_declared_objective(compare):
    run = compare(html=True, **_INCOME_FIRST)
    rows = run.json["results"]
    _shows(max(rows, key=lambda r: r["net_benefit"])["net_benefit"] > rows[0]["net_benefit"],
           "an income winner other than the net-benefit winner")

    table = run.html.split("Scenarios</h2>", 1)[1]
    basis, first = table.split('<tr class="rank-1">', 1)
    assert f"${rows[0]['net_benefit']:,.0f}</td>" in first.split("</tr>", 1)[0]
    assert f"<td>{rows[0]['objective_score']:,.2f}</td>" in first.split("</tr>", 1)[0]
    years = re.search(r'id="yby-data">(.*?)</script>', run.html, re.DOTALL)[1]
    assert json.loads(years)[0]["label"] == rows[0]["label"]
    assert f"Ranked by {_INCOME}: a higher score is better." in basis


def test_exports_name_the_objective_and_show_its_score(compare):
    run = compare(**_INCOME_FIRST)
    assert run.json["objective"] == _INCOME
    assert {r["objective"] for r in run.csv} == {_INCOME}
    for exported, row in zip(run.csv, run.json["results"]):
        assert float(exported["objective_score"]) == pytest.approx(
            _score_from_exported_years(_INCOME, row))


def test_printed_table_names_the_objective_and_shows_its_score(compare):
    run = compare(**_INCOME_FIRST)
    table = _section(run.printed + "=" * 100, "SIMULATE — ALL COMBINATIONS")
    first = next(line for line in table.splitlines() if re.match(r"\s+1 ", line))
    top = run.json["results"][0]
    assert top["label"][:54] in first
    assert f"{top['objective_score']:,.2f}" in first
    assert f"Ranked by {_INCOME}" in run.printed


def test_net_benefit_stays_the_default(compare):
    run = compare()
    rows = run.json["results"]
    net = [r["net_benefit"] for r in rows]
    assert net == sorted(net, reverse=True)
    assert run.json["objective"] == "max_net_benefit"
    assert "Ranked by" not in run.printed


# ── (b) a plan whose retirement spending runs short ranks below the rest ────

def _failure_group(row):
    """What the plan fails to pay. Less than one cent counts as nothing."""
    if row["ruined"] and row["solvency"]["uncovered_shortfall"] >= 0.01:
        return "unpaid"
    return "short" if row["exhausted"] else "pays"


def test_plans_that_run_short_rank_below_every_plan_that_does_not(compare):
    run = compare(**_SHORT_AMONG_FUNDED)
    rows = run.json["results"]
    short = [r["exhausted"] for r in rows]
    _shows(any(s["net_benefit"] > f["net_benefit"]
               for s in rows if s["exhausted"] for f in rows if not f["exhausted"]),
           "a plan that runs short scoring above one that does not")

    outranked = sum(not s for s in short[short.index(True):])
    assert outranked == 0, (
        f"a plan that runs short of retirement spending outranks {outranked} "
        f"plans that do not")
    assert [r["label"] for r in run.csv] == [r["label"] for r in rows]
    assert [r["exhausted"] for r in run.csv] == [str(v) for v in short]


def test_highest_score_does_not_rank_first_when_it_runs_short(compare):
    run = compare(**_SHORT_WINNER)
    rows = run.json["results"]
    scores = [_score_from_exported_years(_INCOME, r) for r in rows]
    _shows(rows[scores.index(max(scores))]["exhausted"],
           "a highest score that runs short")
    _shows(not all(r["exhausted"] or r["ruined"] for r in rows), "a plan that holds up")

    funded = [score for score, r in zip(scores, rows) if not r["exhausted"]]
    assert not rows[0]["exhausted"]
    assert scores[0] == max(funded)


def test_each_retirement_age_shows_its_first_plan_of_the_ranking(compare):
    run = compare(**_SHORT_WINNER)
    plans = {}
    for row in run.json["results"]:
        plans.setdefault(row["retirement_age"], []).append(row)
    _shows(any(max(rows, key=lambda r: r["net_benefit"])["net_benefit"] != rows[0]["net_benefit"]
               for rows in plans.values()),
           "an age whose best net benefit isn't its first plan")
    printed = re.findall(r"^ +(\d\d)  \$ *(-?[\d,]+)  ",
                         _section(run.printed, "RETIREMENT-AGE COMPARISON"), flags=re.MULTILINE)
    assert printed == [(str(age), f"{plans[age][0]['net_benefit']:,.0f}") for age in sorted(plans)]


def test_printed_table_says_what_goes_wrong_in_each_plan(compare):
    run = compare(**_SHORT_AMONG_FUNDED)
    rows = run.json["results"]
    _shows(any(r["exhausted"] for r in rows), "a plan that runs short")
    _shows(not rows[0]["exhausted"] and not rows[0]["ruined"], "a winner that holds up")
    table = _section(run.printed + "=" * 100, "SIMULATE — ALL COMBINATIONS")
    assert table.count("retirement spending runs short") == sum(
        r["exhausted"] for r in rows)
    assert table.count("obligations go unpaid") == sum(r["ruined"] for r in rows)
    assert "The plan ranked first" not in run.printed


# ── Unpaid bills decide the place before the score does (#822) ──────────────

def test_when_every_plan_leaves_bills_unpaid_the_smallest_total_comes_first(compare):
    rows = compare(**_ALL_RUINED).json["results"]
    _shows(all(r["ruined"] for r in rows), "a household that no plan pays for")
    unpaid = [round(r["solvency"]["uncovered_shortfall"], 2) for r in rows]
    _shows(len(set(unpaid)) > 1, "plans that leave different totals unpaid")
    assert unpaid == sorted(unpaid)


def test_plans_that_leave_bills_unpaid_come_last_the_smallest_total_first(compare):
    """Every plan of this household that runs short also leaves bills unpaid. The
    plans that only run short are ranked on made-up rows, in test_ranking.py."""
    rows = compare(**_SHORT_AMONG_FUNDED).json["results"]
    groups = [_failure_group(r) for r in rows]
    unpaid = [round(r["solvency"]["uncovered_shortfall"], 2)
              for r, group in zip(rows, groups) if group == "unpaid"]
    _shows({"pays", "unpaid"} <= set(groups) and len(set(unpaid)) > 1,
           f"plans that pay and different unpaid totals (it has {dict(Counter(groups))})")
    assert groups == sorted(groups, key=["pays", "short", "unpaid"].index)
    assert unpaid == sorted(unpaid)


# ── A ruined plan ranks first only when no other plan pays, and never quietly ─

def test_a_ruined_winner_is_flagged_beside_the_recommendation(compare):
    run = compare(**_ALL_RUINED)
    top = run.json["results"][0]
    _shows(top["ruined"], "a ruined winner")
    solvency = top["solvency"]
    assert (f"⚠ The plan ranked first leaves obligations unpaid from year "
            f"{solvency['first_ruin_year']} of the projection, ${solvency['uncovered_shortfall']:,.0f} in all."
            ) in run.printed
    assert [r["ruined"] for r in run.csv] == [
        "yes" if r["ruined"] else "no" for r in run.json["results"]]


def test_search_report_flags_a_winner_that_leaves_bills_unpaid(compare):
    """No loan-to-value pays for this household. The wording for a winner that
    also runs short is tested on a fabricated row in test_simulate.py."""
    run = compare("--optimize", mortgage=100_000, **_ALL_RUINED)
    top = run.json["results"][0]
    _shows(top["ruined"], "a search winner that leaves obligations unpaid")
    solvency = top["solvency"]
    assert (f"leaves obligations unpaid from year {solvency['first_ruin_year']} of the "
            f"projection, ${solvency['uncovered_shortfall']:,.0f} in all."
            ) in _section(run.printed, "OPTIMIZER RESULTS", rule="=" * 120)


def test_an_unchecked_solvency_never_reads_as_a_pass(compare):
    run = compare(obligations=False)
    assert not run.json["results"][0]["solvency"]["engaged"]
    assert {r["ruined"] for r in run.csv} == {"not checked"}
    reason = run.json["results"][0]["solvency"]["unchecked_reason"]
    assert f"Unpaid obligations were not checked: {reason}" in run.printed


@pytest.mark.parametrize("amount, ruined", [(9_000_000, "yes"), (1_000, "not checked")])
def test_a_dated_bill_alone_never_reads_as_a_pass(compare, amount, ruined):
    """Issue #625: without living costs, the check can only find a bad result."""
    run = compare(obligations=False, bill=amount)
    assert run.csv[0]["ruined"] == ruined
    reason = run.json["results"][0]["solvency"]["unchecked_reason"]
    assert "living costs are not declared" in reason
    said = ("Some costs were left out" if ruined == "yes"
            else "Unpaid obligations were not checked")
    assert f"{said}: {reason}" in run.printed


def test_follow_up_analyses_start_from_the_ranked_top_three(compare):
    run = compare("--sensitivity", "--mortgage-sensitivity", "--mc", "3",
                  **_SHORT_WINNER)
    _shows(any(r["exhausted"] for r in run.json["results"]), "a plan that runs short")
    funded = sorted((_score_from_exported_years(_INCOME, r) for r in run.json["results"]
                     if not r["exhausted"]), reverse=True)
    assert [_score_from_exported_years(_INCOME, r)
            for r in run.json["results"][:3]] == funded[:3]
    top3 = [r["label"] for r in run.json["results"][:3]]

    swept = _section(run.printed, "SENSITIVITY ANALYSIS (return rate sweep)")
    mortgage = _section(run.printed, "MORTGAGE-RATE SENSITIVITY")
    paths = _section(run.printed + "=" * 100, "MONTE CARLO: 3 stochastic paths")
    assert re.findall(r"Scenario: (.+)", mortgage) == [x[:80] for x in top3]
    for label in top3:
        assert label[:54] in swept
    bases = re.findall(r"\(base=\$([-\d,]+)\)", paths)
    assert bases == [f"{r['net_benefit']:,.0f}" for r in run.json["results"][:3]]


def test_follow_up_analyses_show_the_score_that_chose_them(compare):
    run = compare("--sensitivity", "--mortgage-sensitivity", "--mc", "1", **_INCOME_FIRST)
    chosen = [f"#{i}  score {r['objective_score']:,.2f}  {r['label']}"
              for i, r in enumerate(run.json["results"][:3], start=1)]
    for title in ("SENSITIVITY ANALYSIS (return rate sweep)",
                  "MORTGAGE-RATE SENSITIVITY", "MONTE CARLO: 1 stochastic paths"):
        section = _section(run.printed + "=" * 100, title)
        assert f"Ranked by {_INCOME}" in section
        for line in chosen:
            assert line in section


# ── The leverage-risk prompt follows the ranked winner ──────────────────────

def test_leverage_warning_follows_the_objective_winner(compare):
    """The net-benefit winner borrows to invest; the winner under this
    objective does not, so there is no leverage recommendation to stress."""
    run = compare(objective="min_after_tax_estate", **_LEVERED)
    rows = run.json["results"]
    _shows(max(rows, key=lambda r: r["net_benefit"])["use_readvanceable"],
           "a net-benefit winner that borrows to invest")
    winner = max(rows, key=lambda r: r["objective_score"])
    _shows(not winner["use_readvanceable"], "an estate winner that does not")

    assert rows[0]["label"] == winner["label"]
    assert run.launches == []


def test_leverage_summary_compares_with_the_best_ranked_plan_without_it(compare):
    run = compare(objective="max_after_tax_estate", **_LEVERED)
    rows = run.json["results"]
    _shows(rows[0]["use_readvanceable"], "a winner that borrows to invest")
    assert run.launches == [500]
    unlevered = [r for r in rows if not r["use_readvanceable"]]
    best = unlevered[0]["net_benefit"]
    _shows(best < max(r["net_benefit"] for r in unlevered) - 1,
           "a plan without borrowing that ranks first with less net benefit than another")
    assert (f"Best no-SM scenario net benefit: ${best:>10,.0f}"
            in run.printed)


# ── (d) the continuous search reports the engine's figures ──────────────────

def _engine_figures(doc, row, objective_name):
    """Fold the optimum through the search's own engine, independently of how
    the command built its row."""
    cfg = input_contract.to_internal_config(copy.deepcopy(doc))
    config = SimulationConfig.from_dict(cfg)
    name = row["label"].split(" | ")[0]
    found, = (s for s in discover_anchors(cfg)["strategy"] if s["label"] == name)
    strategy = AllocationStrategy(name=name, **{
        k: found[k] for k in (
            "rrsp_pct", "spousal_rrsp_pct", "tfsa_pct", "fhsa_pct", "resp_pct",
            "non_reg_pct", "prioritize_readvanceable", "deduct_later")})
    rates = build_rate_path("Current variable", config.mortgage_rate,
                            config.projection_years, "variable", [config.mortgage_rate])
    declared = ReturnModel.from_dict(doc["assumptions"]["return_model"])
    engine = ScipyOptimizer(config, return_model=declared, rate_path=rates)
    at_optimum = apply_ltv_overlay(config, row["ltv"])
    years, _ = engine._run_simulation(
        at_optimum, strategy, use_readvanceable=row["use_readvanceable"],
        deduct_later=row["deduct_later"], line_draw=at_optimum.line_draw(0.0))
    scored = objective_cfg(at_optimum)
    return {
        "future_value": years[-1].total_assets,
        "total_debt": years[-1].total_debt,
        "net_benefit": OBJECTIVES["max_net_benefit"].evaluate(years, scored),
        "objective_score": OBJECTIVES[objective_name].evaluate(years, scored),
    }


# A $100,000 mortgage is under the search's 30% starting point, so its optimum
# refinances; the example's $340,000 is above it, so its optimum does not.
@pytest.mark.parametrize("mortgage", [100_000, 340_000])
@pytest.mark.parametrize("objective", [None, "max_after_tax_estate"])
def test_search_rows_carry_the_engines_figures(compare, mortgage, objective):
    run = compare("--optimize", mortgage=mortgage, objective=objective, **_LEVERED)
    scored_by = "max_net_benefit" if objective is None else objective
    row = run.json["results"][0]
    expected = _engine_figures(run.doc, row, scored_by)
    _shows(expected["total_debt"] > 0, "a debt at the horizon")

    figures = ("total_debt", "future_value", "net_benefit")
    assert {k: row[k] for k in figures} == pytest.approx(
        {k: expected[k] for k in figures})
    assert row["objective_score"] == pytest.approx(expected["objective_score"])
    assert row["objective_name"] == scored_by
    exported = run.csv[0]
    for figure in figures:
        assert float(exported[figure]) == pytest.approx(expected[figure])
    assert f"${expected['total_debt']:>9,.0f}" in run.printed


def test_search_row_reports_the_loan_to_value_the_household_has(compare):
    """A search that ends below the current loan-to-value refinances nothing:
    the household keeps its mortgage, and the row must say so."""
    run = compare("--optimize", mortgage=340_000, objective=None, **_LEVERED)
    row = run.json["results"][0]
    assert row["cash_out"] == 0
    assert row["ltv"] == pytest.approx(340_000 / 650_000)
    assert "NO CASH-OUT" in run.printed


def test_search_results_export_to_html(compare):
    """The HTML report refuses a row that lacks a field it prints, so a search
    row has to be a whole evaluation."""
    run = compare("--optimize", html=True, mortgage=100_000, objective=None, **_LEVERED)
    assert run.json["results"][0]["label"].split(" | ")[0] in run.html


# ── What the search may recommend ───────────────────────────────────────────

def _fixed(rate):
    return json.dumps({"type": "fixed", "rate": rate})


_SPREAD = json.dumps({"type": "stochastic", "mean": 0.04, "sigma": 0.2, "seed": 1,
                      "n_years": 40})

_REVERTING = json.dumps({"type": "mean_reverting", "long_term_mean": 0.05,
                         "reversion_speed": 0.3, "volatility": 0.1, "initial": 0.05,
                         "seed": 1})


@pytest.fixture
def searches(monkeypatch):
    """What each search of the run under test ended on, by the plan it varied:
    (strategy, readvanceable, deduct later)."""
    ended = {}
    real = ScipyOptimizer.optimize

    def record(self, *args, **kwargs):
        results = real(self, *args, **kwargs)
        strategy, = kwargs["strategies"]
        plan = strategy.name, kwargs["use_readvanceable"], kwargs["deduct_later"]
        ended[plan], = results
        return results

    monkeypatch.setattr(ScipyOptimizer, "optimize", record)
    return ended


def test_search_scores_plans_as_the_engine_does(compare, searches):
    """The declared return is 1%. A search under any other return, or any other
    objective, would optimize a score its own row does not have."""
    run = compare("--optimize", mortgage=100_000, returns=_fixed(0.01), **_LEVERED)
    refinanced = [r["objective_score"] for r in run.json["results"] if r["cash_out"] > 0]
    _shows(refinanced, "a refinance worth making")
    searched = [found.score for found in searches.values()]
    for score in refinanced:
        assert any(score == pytest.approx(found, rel=1e-9) for found in searched), (
            f"no search scored a plan at {score:,.2f}: {searched}")


# A 40% fall in the third year of an otherwise steady 6%.
_CRASH = json.dumps({"type": "stressed", "baseline_rate": 0.06, "crash_year": 2,
                     "crash_pct": 0.4, "recovery_years": 0})


def test_search_follows_the_declared_return(compare, searches):
    """Three documents that differ only in the return they declare. One plan is
    searched in each, and a lower rate or a crash has to score below a steady
    6%. The winners can be different plans, so comparing those would prove
    nothing."""
    plan = "No Readvancing (Baseline)", False, False
    found = {}
    for name, returns in (("3%", _fixed(0.03)), ("a crash", _CRASH), ("6%", _fixed(0.06))):
        searches.clear()
        compare("--optimize", mortgage=340_000, returns=returns, **_LEVERED)
        _shows(plan in searches, f"a search of {plan} at {name}")
        found[name] = searches[plan]
        _shows(math.isfinite(found[name].score), f"a search at {name} that did not fail")
    _shows(len({search.optimal_params["ltv"] for search in found.values()}) == 1,
           "one loan-to-value under every return")
    scores = {name: f"{search.score:,.2f}" for name, search in found.items()}
    assert found["3%"].score < found["6%"].score, f"the same plan scores {scores}"
    assert found["a crash"].score < found["6%"].score, f"the same plan scores {scores}"


def test_search_never_assumes_a_return_nobody_declared():
    """The input contract requires one, so only a direct caller can leave it
    out. The search must refuse, not fall back to a rate of its own."""
    household = input_contract.to_internal_config(_doc(mortgage=130_000, until_age=56))
    anchors = discover_anchors(household)
    del household["return_model"]
    with pytest.raises(ValueError, match="return_model .* does not declare rate"):
        simulate.run_scipy_optimization(household, anchors, OBJECTIVES["max_net_benefit"])


def test_the_optimize_command_ranks_a_refinance(tmp_path):
    """The command as a person runs it, in its own process, on a document that
    declares a crash: whatever the search imports or parses has to work. A
    search whose every evaluation fails stays at its 30% start, so the
    refinance has to be another one."""
    source, report = tmp_path / "input.json", tmp_path / "r.json"
    source.write_text(json.dumps(_doc(mortgage=130_000, until_age=56, returns=_CRASH)))
    done = subprocess.run(
        [sys.executable, simulate.__file__, "--input", str(source), "--optimize",
         "--json", str(report)],
        cwd=tmp_path, env={**os.environ, "HOME": str(tmp_path)},
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    results = json.loads(report.read_text())["results"]
    rank, refinance = next((n, r) for n, r in enumerate(results, 1)
                           if "| Refinance to " in r["label"])
    assert refinance["ltv"] == pytest.approx(0.80)
    line = rf"^ +{rank} +{re.escape(refinance['label'][:50])}"
    assert re.search(line, done.stdout, re.M), "the refinance is not in the printed table"


def test_search_optimizes_the_declared_objective(compare, searches):
    """Every search starts at 30% on a home mortgaged at 20%. Net benefit
    rewards borrowing the most, and an estate that should end near zero rewards
    not borrowing, so the two objectives pull the searches opposite ways.

    Not proven here: that a search reaches the best loan between those ends. It
    can stop before it."""
    household = {"mortgage": 130_000, "until_age": 56}
    ended, first, report = {}, {}, {}
    for objective in (None, "min_after_tax_estate"):
        searches.clear()
        run = compare("--optimize", objective=objective, **household)
        _shows(searches, "any search")
        ended[objective] = [found.optimal_params["ltv"] for found in searches.values()]
        first[objective] = run.json["results"][0]
        report[objective] = _section(run.printed, "OPTIMIZER RESULTS", rule="=" * 120)
    assert min(ended[None]) == pytest.approx(0.80)
    assert first[None]["cash_out"] == pytest.approx(0.80 * 650_000 - 130_000)
    assert "REFINANCE TO 80% LOAN-TO-VALUE" in report[None]
    assert max(ended["min_after_tax_estate"]) <= 0.20
    assert first["min_after_tax_estate"]["cash_out"] == 0
    assert "NO CASH-OUT" in report["min_after_tax_estate"]
    assert "Ranked by min_after_tax_estate" in report["min_after_tax_estate"]


def test_search_can_refinance_without_a_declared_refinance_option(compare):
    run = compare("--optimize", mortgage=100_000, refinance=False, **_LEVERED)
    assert run.json["results"][0]["cash_out"] > 0


def test_a_refinance_that_changes_nothing_is_not_recommended(compare):
    """Retirement income does not depend on the loan-to-value here, so the
    search never leaves its 30% starting point."""
    run = compare("--optimize", mortgage=100_000, objective=_INCOME, spending=60_000)
    assert run.json["results"][0]["cash_out"] == 0
    assert "NO CASH-OUT" in run.printed


# scipy differences two refused scores (inf - inf) on its way to giving up.
@pytest.mark.filterwarnings("ignore:invalid value encountered:RuntimeWarning")
def test_a_refused_search_is_reported_as_refused_everywhere(compare):
    """$350,000 drawn on the line leaves some searches on a refinance above the
    80% charge. The current mortgage is a plan of its own, never their result."""
    run = compare("--optimize", html=True, mortgage=100_000, heloc_drawn=350_000,
                  **_LEVERED)
    refused = run.json["refused"]
    _shows(refused, "a refused refinance")
    ranked = {r["label"]: r for r in run.json["results"]}
    in_csv = {r["label"]: r for r in run.csv}
    page = html.unescape(run.html)
    assert f"The engine refused the refinance {len(refused)} of the searches" in run.printed
    for search in refused:
        assert "Refinance to" in search["label"]
        assert "charge limit" in search["reason"]
        assert search["label"] not in ranked
        assert in_csv[search["label"]]["refused"] == search["reason"]
        assert in_csv[search["label"]]["rank"] == in_csv[search["label"]]["net_benefit"] == ""
        for text in (run.printed, page):
            assert search["label"] in text
            assert search["reason"] in text
        current = search["label"].rsplit(" | ", 1)[0] + " | Current mortgage"
        assert ranked[current]["cash_out"] == 0
    assert all(r["refused"] == "" for r in run.csv if r["label"] in ranked)


def test_each_plan_is_labelled_as_what_it_is(compare):
    rows = compare("--optimize", mortgage=100_000, **_LEVERED).json["results"]
    _shows({r["cash_out"] > 0 for r in rows} == {True, False}, "both kinds of plan")
    for r in rows:
        assert r["label"].endswith(
            f"Refinance to {r['ltv']:.1%}" if r["cash_out"] else "Current mortgage")


@pytest.mark.parametrize("returns", [_SPREAD, _REVERTING])
def test_search_refuses_an_objective_it_cannot_score(compare, returns):
    with pytest.raises(SystemExit, match="max_cvar_terminal.*spread of many random"):
        compare("--optimize", mortgage=100_000, objective="max_cvar_terminal",
                returns=returns)


def test_search_accepts_a_risk_objective_when_returns_are_certain(compare):
    run = compare("--optimize", mortgage=100_000, objective="max_cvar_terminal",
                  **_LEVERED)
    assert run.json["objective"] == "max_cvar_terminal"
    assert run.json["results"]


def _breach(name):
    return InvariantBreachedError(name, [Violation(2026, "injected", 1.0)], 11)


@pytest.mark.parametrize("bug", [
    TypeError("programming error"), _breach("mortgage_conserves_principal"),
    _breach("heloc_interest_fully_accounted"), _breach("heloc_within_revolving_limit"),
], ids=lambda bug: getattr(bug, "invariant_name", type(bug).__name__))
def test_search_stops_on_a_bug_instead_of_listing_a_refusal(compare, monkeypatch, bug):
    _fail_every_refinance(monkeypatch, bug)
    with pytest.raises(type(bug)) as stopped:
        compare("--optimize", mortgage=100_000, until_age=57, heloc=True)
    assert stopped.value is bug


def test_search_lists_a_loan_over_the_charge_limit_as_refused(compare, monkeypatch):
    refusal = _breach("total_secured_debt_within_charge_limit")
    _fail_every_refinance(monkeypatch, refusal)
    run = compare("--optimize", mortgage=100_000, until_age=58, heloc=True)
    reason = " ".join(str(refusal).split())
    assert {r["reason"] for r in run.json["refused"]} == {reason}
    assert all(r["cash_out"] == 0 for r in run.json["results"])


def _fail_every_refinance(monkeypatch, error):
    real = simulate.evaluate_strategy_with_simulation

    def fail(*args, **kwargs):
        if kwargs["config"].cash_out + kwargs["line_draw"] > 0:
            raise error
        return real(*args, **kwargs)

    monkeypatch.setattr(simulate, "evaluate_strategy_with_simulation", fail)
