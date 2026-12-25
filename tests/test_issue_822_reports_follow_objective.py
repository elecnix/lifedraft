"""Issue #822: every file that ``family-optimize`` writes ranks the plans as its screen
does, by the household's own objective.

The couple of issue #819 saves 8,000 in a TFSA or in an FHSA, and owes a loan payment.
The FHSA plan leaves part of it unpaid, so it comes last. The TFSA plan ends with 4,973.93
and ``no_readvance`` with 4,933.47: net benefit puts the first one ahead, and
``min_after_tax_estate``, which prefers to leave less, the other one.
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


@pytest.fixture(scope="module")
def optimized(tmp_path_factory):
    """The real command, once per objective: what it prints and every file it writes."""
    runs = {}

    def run(*flags):
        if flags in runs:
            return runs[flags]
        out = tmp_path_factory.mktemp("optimize")
        source = out / "input.json"
        source.write_text(json.dumps(couple_saving_in_a_tfsa_or_an_fhsa()), encoding="utf-8")
        argv = ["family-optimize", "--input", str(source), "--export-csv", *flags]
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
        runs[flags] = SimpleNamespace(
            screen=screen, estate=estate, plans=json.loads(read("report.json"))["scenarios"],
            text=read("report.txt"), html=html.unescape(read("report.html")),
            markdown=read("report.md").replace("\\_", "_"),
            table=rows("strategy_results.csv"), years=rows("strategy_results_year_by_year.csv"))
        return runs[flags]

    return run


def _screen_order(run):
    return re.findall(r"^  \d+ +(\S+)", run.screen, flags=re.MULTILINE)


def _above_first_plan(run, where):
    """A ranked table from its title to its first plan, and that plan's name."""
    page, title, first = {
        "screen": (run.screen, "", r"^  1 +(\S+)"),
        "text": (run.text, "Top 3 scenarios:", r"^  1 +(\S+)"),
        "html": (run.html, "Top 3 Scenarios</h2>", r"<tr class=\"rank-1\"><td>1</td><td>([^<]+)</td>"),
        "markdown": (run.markdown, "## Top 3 Scenarios", r"^\| 1 \| (\S+) \|"),
    }[where]
    table = page.split(title, 1)[1] if title else page
    row = re.search(first, table, flags=re.MULTILINE)
    return table[:row.start()], row[1]


def _first_plan(run, where):
    if where == "json":
        return run.plans[0]["strategy"]
    if where == "plans csv":
        return run.table[0]["strategy"]
    if where == "years csv":
        # This file has no name for these plans: the assets say which one it holds.
        assets = float(run.years[0]["total_assets"])
        name, = (p["strategy"] for p in run.plans if p["year_by_year"][0]["total_assets"] == assets)
        return name
    return _above_first_plan(run, where)[1]


def test_the_exported_file_lists_the_plans_in_the_order_of_the_screen(optimized):
    """The FHSA plan has the best net benefit and leaves a bill unpaid."""
    run = optimized()
    assert max(run.plans, key=lambda p: p["net_benefit"])["strategy"] == "fhsa"
    assert _screen_order(run) == ["tfsa", "no_readvance", "fhsa"]
    assert [row["strategy"] for row in run.table] == _screen_order(run)


@pytest.mark.parametrize("where", [
    "text", "html", "markdown", "json", "years csv", "plans csv"])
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


@pytest.mark.parametrize("where", ["screen", "text", "html", "markdown"])
def test_net_benefit_needs_no_such_line(optimized, where):
    assert "Ranked by" not in getattr(optimized(), where)


def test_the_estate_table_names_the_objective_it_disagrees_with(optimized):
    estate = optimized("--objective", _LEAVE_LESS).estate
    message = estate.split("THE TWO OBJECTIVES DISAGREE", 1)[1]
    named = re.findall(r"^ +(\S+) ranks first: +(\S+)", message, flags=re.MULTILINE)
    assert named == [(_LEAVE_LESS, "no_readvance"), ("max_after_tax_estate", "tfsa")]
