"""The HTML report's Execution Plan shows the winning plan's own years (issue #226).

It used to simulate the household a second time, always with the Balanced
profile, a 5% mortgage and the whole home-equity line invested, and print that
under whichever plan had won. Each figure here is compared with the ranked row,
so a change to the engine moves both sides together.
"""
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import input_contract
import simulate
from optimize import run_optimization
from output_plugins import HtmlReport
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from test_compare_scenarios_ranking import _doc
from test_issue_595_no_home import _household

_REPO = Path(__file__).resolve().parents[1]
_ACCOUNTS = {"RRSP (Primary)": "primary_rrsp", "RRSP (Spousal)": "spousal_rrsp",
             "RRSP (Spouse)": "spouse_rrsp", "TFSA (Primary)": "primary_tfsa",
             "TFSA (Spouse)": "spouse_tfsa", "RESP": "resp", "Non-Reg/SM": "non_reg"}
_BALANCES = {**{label: key for label, key in _ACCOUNTS.items()},
             "RESP": "resp_balance", "Non-Reg/SM": "non_reg_balance"}
_NO_YEARS = "This run kept no yearly results"


def _plan(page):
    """The Execution Plan card as the reader sees it, and its table rows."""
    card = page[page.index("Execution Plan"):page.index("Scenarios</h2>")]
    rows = [[html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
             for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", card, re.S)]
    return html.unescape(re.sub(r"<[^>]+>", "", card)), [row for row in rows if row]


def _money(amount):
    return f"${amount:,.0f}"


def _assert_years_are_the_rows(page, row):
    text, cells = _plan(page)
    for label, key in _ACCOUNTS.items():
        shown = [cell for cell in cells if cell[0] == label]
        years = row["year_by_year"]
        paid = [_money(year["contributions"].get(key, 0.0)) for year in years]
        held = [_money(year[_BALANCES[label]]) for year in years]
        # The first is the Year 1 table, the rest are the yearly tables.
        assert [cell[1] for cell in shown] == [paid[0]] + paid[:10], label
        assert [cell[2] for cell in shown[1:]] == held[:10], label
    for year in row["year_by_year"][:10]:
        assert f"RRSP tax savings {_money(year['rrsp_tax_savings'])}" in text


def _ready_to_invest(page):
    return next(cell[1] for cell in _plan(page)[1] if cell[-1] == "Ready to invest")


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    """optimize.py on a shipped document that Balanced doesn't win."""
    out = tmp_path_factory.mktemp("example")
    done = subprocess.run(
        [sys.executable, "optimize.py", "--input",
         "examples/lifedraft/minimal-two-adult/input.json", "--workers", "2",
         "--html", str(out / "r.html"), "--json", str(out / "r.json")],
        cwd=_REPO, capture_output=True, text=True, timeout=600,
        env={**os.environ, "HOME": str(out), "PYTHONPATH": str(_REPO)})
    assert done.returncode == 0, done.stderr[-2000:]
    scenarios = json.loads((out / "r.json").read_text())["scenarios"]
    return (out / "r.html").read_text(), scenarios


def test_the_plan_is_named_after_the_winner(example):
    page, scenarios = example
    text, _ = _plan(page)
    assert f"Scenario: {scenarios[0]['strategy']} |" in text


def test_the_plan_shows_the_winners_years(example):
    page, scenarios = example
    _assert_years_are_the_rows(page, scenarios[0])


def test_an_undrawn_line_is_not_ready_to_invest(example):
    page, scenarios = example
    assert scenarios[0]["draw_fraction"] == 0
    assert _ready_to_invest(page) == _money(scenarios[0]["cash_out"])


@pytest.fixture(scope="module")
def household():
    path_doc = _doc(until_age=50, heloc=True)
    return input_contract.to_internal_config(path_doc)


def _optimize(cfg, plan=None, **options):
    """The rows as optimize.py reports them: it adds the refinance to each."""
    rows = run_optimization(cfg, overlay=plan, **options)
    for row in rows:
        row["cash_out"] = plan.cash_out if plan else 0.0
        row["ltv"] = 0.5
    return rows


def _page(cfg, **options):
    rows = _optimize(cfg, **options)
    return HtmlReport(rows, cfg).render(), rows


def test_a_drawn_line_is_ready_to_invest(household):
    page, rows = _page(household, draw_fraction_options=[0.5])
    margin = household["property"]["margin_available"]
    assert margin > 0 and rows[0]["draw_fraction"] == 0.5
    assert _ready_to_invest(page) == _money(margin / 2)
    _assert_years_are_the_rows(page, rows[0])


def test_a_row_without_a_drawn_amount_is_not_guessed(household):
    rows = _optimize(household)
    del rows[0]["margin_drawn"]
    page = HtmlReport(rows, household).render()
    assert _ready_to_invest(page) == "Not available"


@pytest.mark.parametrize("command", ["optimize", "simulate"])
@pytest.mark.parametrize("draw", [0.0, 0.5])
def test_a_refinance_and_a_draw_are_what_the_engine_invested(household, command, draw, monkeypatch):
    """The refinance uses up part of the line, so half of the line is half of
    what is left. The lump sum is read from the engine, not worked out here."""
    invested = []
    run = FamilySimulation.run

    def spy(self, *args, **kwargs):
        invested.append(self.lump_sum)
        return run(self, *args, **kwargs)

    monkeypatch.setattr(FamilySimulation, "run", spy)
    margin, cash_out = household["property"]["margin_available"], 10_000
    assert margin > cash_out
    plan = ScenarioOverlay(label="Both", cash_out=cash_out, draw_fraction=draw,
                           mortgage_rate=household["property"]["mortgage_rate"],
                           refinance_amortization_years=20)
    if command == "optimize":
        rows = _optimize(household, plan, draw_fraction_options=[draw])
    else:
        rows = [simulate.evaluate_overlay(household, plan)]
    assert rows[0]["draw_fraction"] == draw
    assert rows[0]["margin_drawn"] == pytest.approx((margin - cash_out) * draw)
    assert set(invested) == {rows[0]["cash_out"] + rows[0]["margin_drawn"]}
    page = HtmlReport(rows, household).render()
    assert _ready_to_invest(page) == _money(invested[0])


def test_a_run_without_yearly_results_says_so(household):
    page, rows = _page(household, include_year_by_year=False)
    text, cells = _plan(page)
    assert not rows[0]["year_by_year"]
    assert _NO_YEARS in text
    assert not [cell for cell in cells if cell[0] in _ACCOUNTS]
    assert _NO_YEARS not in _page(household)[0]


@pytest.mark.parametrize("home", [True, False])
def test_compare_scenarios_shows_its_winners_years(home):
    cfg = input_contract.to_internal_config(_household(home=home, mortgage=home))
    overlays = simulate.build_all_overlays(cfg, simulate._discover_plans(cfg))
    rows = [simulate.evaluate_overlay(cfg, plan["overlay"], plan["strategy_alloc"])
            for plan in overlays[:2]]
    page = HtmlReport(rows, cfg).render()
    text, _ = _plan(page)
    assert f"Scenario: {rows[0]['label']} |" in text
    _assert_years_are_the_rows(page, rows[0])
    if home:
        assert _ready_to_invest(page) == _money(rows[0]["cash_out"])
    else:
        assert "Sources & Uses" not in text


def test_the_report_runs_without_the_engine(household, tmp_path):
    """The report prints what the run produced, so it needs none of the code
    that produces it."""
    rows = _optimize(household)
    (tmp_path / "run.json").write_text(json.dumps([rows, household], default=str))
    done = subprocess.run([sys.executable, "-c", """
import importlib.abc, json, sys
class NoEngine(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("simulation", "scenario_overlay", "strategy", "jurisdiction", "countries"):
            raise RuntimeError("the report imported " + name)
sys.meta_path.insert(0, NoEngine())
from output_plugins import HtmlReport
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
rows, cfg = json.load(open(sys.argv[1]))
print(HtmlReport(rows, cfg).render())
""", str(tmp_path / "run.json")], cwd=_REPO, capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONPATH": str(_REPO), "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr[-1500:]
    _assert_years_are_the_rows(done.stdout, rows[0])
