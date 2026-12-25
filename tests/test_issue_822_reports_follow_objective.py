"""Issue #822: every file that ``family-optimize`` writes ranks the plans as its screen
does, by the household's own objective.

The couple of issue #819 saves 8,000 in a TFSA or in an FHSA, and owes a loan payment.
The FHSA plan leaves part of it unpaid, so it comes last. The TFSA plan ends with 4,973.93
and ``no_readvance`` with 4,933.47: net benefit puts the first one ahead, and
``min_after_tax_estate``, which prefers to leave less, the other one. They owe nothing at
the end, so that score is what they leave with a minus sign.

With ``jobs=True`` they also compare two job choices with the same pay, so each choice has
the same three plans.
"""
import contextlib
import csv
import html
import io
import json
import re
import sys
from types import SimpleNamespace

import pytest

import optimize
import output_paths
from _issue_819_household import couple_saving_in_a_tfsa_or_an_fhsa

_LEAVE_LESS = "min_after_tax_estate"
_BASIS = f"Ranked by {_LEAVE_LESS}: a higher score is better."
_JOBS = [{"id": "stay", "label": "Stay", "overrides": []},
         {"id": "move", "label": "Move", "overrides": []}]


@pytest.fixture(scope="module")
def optimized(tmp_path_factory):
    """The real command, once per objective: what it prints and every file it writes."""
    runs = {}

    def run(*flags, jobs=False, payment=24_000):
        key = (flags, jobs, payment)
        if key in runs:
            return runs[key]
        out = tmp_path_factory.mktemp("optimize")
        source = out / "input.json"
        doc = couple_saving_in_a_tfsa_or_an_fhsa(payment)
        if jobs:
            doc["decisions"]["income"] = _JOBS
        source.write_text(json.dumps(doc), encoding="utf-8")
        argv = ["family-optimize", "--input", str(source), "--export-csv",
                "--save-session", str(out / "session.jsonl"), *flags]
        for kind in ("json", "txt", "html", "md"):
            argv += [f"--{kind}", str(out / f"report.{kind}")]
        printed = io.StringIO()
        with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(printed):
            patch.setattr(sys, "argv", argv)
            patch.setattr(output_paths, "CACHE_DIR", str(out))
            optimize.main()

        def read(name):
            return (out / name).read_text(encoding="utf-8")

        def rows(name):
            with open(out / name, newline="", encoding="utf-8") as f:
                return list(csv.DictReader(f))

        screen, estate = printed.getvalue().split("RANKED STRATEGIES", 1)[1].split(
            "AFTER-TAX ESTATE", 1)
        runs[key] = SimpleNamespace(
            screen=screen, estate=estate, plans=json.loads(read("report.json"))["scenarios"],
            text=read("report.txt"), html=html.unescape(read("report.html")),
            markdown=read("report.md").replace("\\_", "_"),
            table=rows("strategy_results.csv"), years=rows("strategy_results_year_by_year.csv"),
            session=json.loads(read("session.jsonl"))["scenarios"])
        return runs[key]

    return run


def _screen_order(run):
    return re.findall(r"^  \d+ +(\S+)", run.screen, flags=re.MULTILINE)


def _ranked_table(run, where):
    return {
        "screen": lambda: run.screen,
        "text": lambda: re.split(r"Top 3 scenarios:|5 best plans for each job choice:", run.text)[1],
        "html": lambda: re.split(
            r"(?:Top 3 Scenarios|5 Best Plans for Each Job Choice)</h2>", run.html)[1],
        "markdown": lambda: re.split(
            r"## (?:Top 3 Scenarios|5 Best Plans for Each Job Choice)", run.markdown)[1],
    }[where]()


def _above_first_plan(run, where):
    """A ranked table from its title to its first plan, and that plan's line."""
    table = _ranked_table(run, where)
    first = {"html": r"^ *<tr class=\"rank-1\"><td>1</td>.*$", "markdown": r"^\| 1 \|.*$"}
    row = re.search(first.get(where, r"^  1 .*$"), table, flags=re.MULTILINE)
    return table[:row.start()], row[0]


def _first_plan(run, where):
    if where == "json":
        return run.plans[0]["strategy"]
    if where == "plans csv":
        return run.table[0]["strategy"]
    if where == "session":
        return run.session[0]["strategy"]
    if where == "years csv":
        # This file has no name for these plans: the assets say which one it holds.
        assets = float(run.years[0]["total_assets"])
        name, = (p["strategy"] for p in run.plans if p["year_by_year"][0]["total_assets"] == assets)
        return name
    _, line = _above_first_plan(run, where)
    return re.search(r"(?:^  1 +|<td>1</td><td>|^\| 1 \| )([a-z_]+)", line)[1]


def _recommendation(run):
    """The screen's table of the best plan for each job choice: what stands above its
    first row, and the row of each job."""
    section = run.estate.split("RECOMMENDATION BY INCOME SCENARIO", 1)[1]
    rows = list(re.finditer(r"^  (?:Stay|Move) .*$", section, flags=re.MULTILINE))[:2]
    return section[:rows[0].start()], [row[0] for row in rows]


def _best_plan_per_job(run, where):
    """The first plan of each job choice, by the job's label."""
    if where == "json":
        found = [(p["income_scenario_label"], p["strategy"]) for p in run.plans]
    elif where == "recommendation":
        found = re.findall(r"^  (Stay|Move) +([a-z_]+)", run.estate.split(
            "RECOMMENDATION BY INCOME SCENARIO", 1)[1], flags=re.MULTILINE)
    else:
        found = re.findall(r"(?:^  \d+ +|<td>\d+</td><td>|^\| \d+ \| )(Stay|Move)"
                           r"(?: +| \| |</td><td>)([a-z_]+)",
                           _ranked_table(run, where), flags=re.MULTILINE)
    best = {}
    for job, plan in found:
        best.setdefault(job, plan)
    return best


def test_the_exported_file_lists_the_plans_in_the_order_of_the_screen(optimized):
    """The FHSA plan has the best net benefit and leaves a bill unpaid."""
    run = optimized()
    assert max(run.plans, key=lambda p: p["net_benefit"])["strategy"] == "fhsa"
    assert _screen_order(run) == ["tfsa", "no_readvance", "fhsa"]
    assert [row["strategy"] for row in run.table] == _screen_order(run)


@pytest.mark.parametrize("where", [
    "text", "html", "markdown", "json", "years csv", "plans csv", "session"])
def test_each_file_puts_the_same_plan_first_as_the_screen(optimized, where):
    run = optimized("--objective", _LEAVE_LESS)
    paying = [p for p in run.plans if not p["ruined"]]
    assert max(paying, key=lambda p: p["net_benefit"])["strategy"] == "tfsa"
    assert _screen_order(run) == ["no_readvance", "tfsa", "fhsa"]
    assert _first_plan(run, where) == "no_readvance"


@pytest.mark.parametrize("where", ["screen", "text", "html", "markdown"])
def test_each_ranked_table_names_an_objective_other_than_net_benefit(optimized, where):
    above, _ = _above_first_plan(optimized("--objective", _LEAVE_LESS), where)
    assert above.count(_BASIS) == 1


@pytest.mark.parametrize("jobs", [False, True])
@pytest.mark.parametrize("where", ["screen", "text", "html", "markdown"])
def test_each_ranked_table_shows_the_score_that_ordered_it(optimized, where, jobs):
    above, line = _above_first_plan(optimized("--objective", _LEAVE_LESS, jobs=jobs), where)
    assert "Score" in above
    assert "-4,933.47" in line


@pytest.mark.parametrize("where", ["screen", "text", "html", "markdown"])
def test_net_benefit_needs_no_such_line_and_no_score(optimized, where):
    assert "Ranked by" not in getattr(optimized(), where)
    assert "Score" not in _above_first_plan(optimized(), where)[0]


@pytest.mark.parametrize("where", ["text", "html", "markdown", "json"])
def test_each_job_choice_has_the_same_best_plan_on_the_screen_and_in_each_report(
        optimized, where):
    run = optimized("--objective", _LEAVE_LESS, jobs=True)
    best = {"Stay": "no_readvance", "Move": "no_readvance"}
    assert _best_plan_per_job(run, where) == best
    assert _best_plan_per_job(run, "recommendation") == best


def test_the_recommendation_for_each_job_choice_shows_what_it_is_ranked_on(optimized):
    """``tfsa`` has the better net benefit and pays everything too, so without its score
    the choice of ``no_readvance`` looks wrong."""
    above, rows = _recommendation(optimized("--objective", _LEAVE_LESS, jobs=True))
    assert above.count(_BASIS) == 1
    assert "Score" in above
    assert [row.split()[-1] for row in rows] == ["-4,933.47", "-4,933.47"]


def test_under_net_benefit_the_recommendation_shows_neither(optimized):
    above, rows = _recommendation(optimized(jobs=True))
    assert "Ranked by" not in above
    assert "Score" not in above
    assert [row.split()[-1] for row in rows] == ["4,974", "4,974"]


def test_the_recommendation_shows_no_score_for_a_plan_that_leaves_bills_unpaid(optimized):
    """With 36,000 due, every plan leaves bills unpaid. The table hides such a plan's
    amount (#679), and its score can be that amount."""
    run = optimized("--objective", "max_after_tax_estate", jobs=True, payment=36_000)
    assert all(p["ruined"] for p in run.plans)
    above, rows = _recommendation(run)
    assert "Score" in above
    assert all("RUIN" in row for row in rows)
    assert [row.split()[-1] for row in rows] == ["—", "—"]


def test_a_job_choice_is_not_recommended_a_plan_that_leaves_bills_unpaid(optimized):
    """Under net benefit too: the FHSA plan has the best score and leaves a bill unpaid."""
    run = optimized(jobs=True)
    assert max(run.plans, key=lambda p: p["net_benefit"])["strategy"] == "fhsa"
    assert _best_plan_per_job(run, "recommendation") == {"Stay": "tfsa", "Move": "tfsa"}


def test_the_estate_table_names_the_objective_it_disagrees_with(optimized):
    estate = optimized("--objective", _LEAVE_LESS).estate
    message = estate.split("THE TWO OBJECTIVES DISAGREE", 1)[1]
    named = re.findall(r"^ +(\S+) ranks first: +(\S+)", message, flags=re.MULTILINE)
    assert named == [(_LEAVE_LESS, "no_readvance"), ("max_after_tax_estate", "tfsa")]
