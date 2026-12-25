"""Issue #226: the HTML report's Execution Plan shows the years of the plan ranked first.

It used to simulate the household again, with the Balanced profile and a 5% mortgage, and
to print that under whichever plan had won. Each figure here is compared with the ranked
plan's own row, so a change to the engine moves both sides together.

All the households are invented.
"""
import contextlib
import copy
import html
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import input_contract
import optimize
import output_paths
import simulate
from _issue_819_household import couple_saving_in_a_tfsa_or_an_fhsa
from objective import MAX_NET_BENEFIT
from optimize import run_optimization
from output_plugins import HtmlReport
from ranking import rank_results
from report_fields import MissingReportField
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from test_compare_scenarios_ranking import _doc

_REPO = Path(__file__).resolve().parents[1]
# Each account in the plan: its key in a year's contributions, and its balance.
_ACCOUNTS = {
    "RRSP (Primary)": ("primary_rrsp", "primary_rrsp"),
    "RRSP (Spousal)": ("spousal_rrsp", "spousal_rrsp"),
    "RRSP (Spouse)": ("spouse_rrsp", "spouse_rrsp"),
    "TFSA (Primary)": ("primary_tfsa", "primary_tfsa"),
    "TFSA (Spouse)": ("spouse_tfsa", "spouse_tfsa"),
    "RESP": ("resp", "resp_balance"),
    "Non-Reg/SM": ("non_reg", "non_reg_balance")}
_NO_YEARS = "This run kept no yearly results"
_LOANS = "Sources & Uses of Funds"
# What the plan used to say of every household, whatever its results.
_SAID_OF_EVERYONE = ("deduct now", "deduct immediately", "lower MTR", "HELOC investment",
                     "Refund applied to HELOC paydown", "80% LTV")


def _plan(page):
    """The Execution Plan as the reader sees it, and the cells of its table rows."""
    card = page.split("Execution Plan", 1)[1].split('<div class="card">', 1)[0]
    rows = [[html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
             for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", card, re.S)]
    return html.unescape(re.sub(r"<[^>]+>", "", card)), [row for row in rows if row]


def _money(amount):
    return f"${amount:,.0f}"


def _rows_of(page, account):
    """The account's row in the Year 1 table, then in each yearly table."""
    return [cells for cells in _plan(page)[1] if cells[0] == account]


def _assert_years_are_the_rows(page, plan):
    text, _ = _plan(page)
    years = plan["year_by_year"][:10]
    assert years
    for account, (paid_key, held_key) in _ACCOUNTS.items():
        shown = _rows_of(page, account)
        paid = [_money(year["contributions"].get(paid_key, 0.0)) for year in years]
        assert [cells[1] for cells in shown] == [paid[0], *paid], account
        assert [cells[2] for cells in shown[1:]] == [_money(y[held_key]) for y in years], account
    for year in years:
        assert f"RRSP tax savings {_money(year['rrsp_tax_savings'])}" in text


def _ready_to_invest(page):
    return next(cells[1] for cells in _plan(page)[1] if cells[-1] == "Ready to invest")


# ── family-optimize, from the household's document to the page ──────────────

def _shipped_example():
    """With one job choice. Balanced isn't its winner."""
    with open(_REPO / "examples/lifedraft/minimal-two-adult/input.json", encoding="utf-8") as f:
        doc = json.load(f)
    doc["decisions"]["income"] = doc["decisions"]["income"][:1]
    return doc


def _one_adult():
    """Earns 60,000, spends 40,000 and has 100,000 in a TFSA with no room left. A bill of
    50,000 comes in 2026, and a gift of 30,000 in 2027. Everything goes to the TFSA."""
    doc = couple_saving_in_a_tfsa_or_an_fhsa()
    doc["people"] = doc["people"][:1]
    adult, = doc["people"]
    adult["relationships"] = []
    adult["room"]["fhsa"] = None
    adult["room"]["tfsa"]["contribution_room"] = 0
    doc["accounts"] = [a for a in doc["accounts"] if a["kind"] == "tfsa"]
    tfsa, = doc["accounts"]
    tfsa.update(beneficiary=None, successor_holder=None)
    tfsa["balance"]["amount"] = 100_000
    doc["liabilities"] = []
    doc["cash_flows"] = [
        {"id": name, "owner": None, "date": date, "amount": amount,
         "tax_treatment": "tax_free", "description": "round test amount"}
        for name, date, amount in (("bill_a", "2026-10-01", -50_000),
                                   ("gift_a", "2027-03-01", 30_000))]
    doc["household_budget"] = {"annual_living_costs": 40_000}
    beliefs, decisions = doc["assumptions"], doc["decisions"]
    beliefs["savings_rate"] = 0.0
    beliefs["mortality"] = [m for m in beliefs["mortality"] if m["person"] == adult["id"]]
    decisions["horizon"]["until_age"] = 49
    decisions["retirement_age"] = decisions["retirement_age"][:1]
    decisions["contribution_strategy"] = decisions["contribution_strategy"][:1]
    return doc


_HOUSEHOLDS = {"shipped": _shipped_example, "one adult": _one_adult,
               "couple": couple_saving_in_a_tfsa_or_an_fhsa}


@pytest.fixture(scope="module")
def command(tmp_path_factory):
    """The real command, once per household and flags."""
    runs = {}

    def run(household, *flags):
        key = (household, flags)
        if key in runs:
            return runs[key]
        out = tmp_path_factory.mktemp("optimize")
        source = out / "input.json"
        source.write_text(json.dumps(_HOUSEHOLDS[household]()), encoding="utf-8")
        printed = io.StringIO()
        with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(printed):
            patch.setattr(sys, "argv", [
                "family-optimize", "--input", str(source), "--html", str(out / "r.html"),
                "--json", str(out / "r.json"), *flags])
            patch.setattr(output_paths, "CACHE_DIR", str(out))
            optimize.main()
        runs[key] = SimpleNamespace(
            page=(out / "r.html").read_text(encoding="utf-8"),
            plans=json.loads((out / "r.json").read_text(encoding="utf-8"))["scenarios"],
            first_on_screen=re.search(
                r"^  1 +(\S+)", printed.getvalue().split("RANKED STRATEGIES", 1)[1],
                flags=re.MULTILINE)[1],
            cfg=input_contract.load_and_map(str(source)))
        return runs[key]

    return run


def test_the_plan_is_named_after_the_winner(command):
    run = command("shipped")
    assert not run.plans[0]["strategy"].startswith("balanced")
    assert f"Scenario: {run.plans[0]['strategy']} |" in _plan(run.page)[0]


def test_the_plan_shows_the_winners_years(command):
    run = command("shipped")
    _assert_years_are_the_rows(run.page, run.plans[0])


def test_an_undrawn_line_is_not_ready_to_invest(command):
    run = command("shipped")
    winner = run.plans[0]
    assert run.cfg["property"]["margin_available"] > 0 and winner["cash_out"] > 0
    assert winner["draw_fraction"] == 0
    assert _ready_to_invest(run.page) == _money(winner["cash_out"])


def test_the_plan_is_the_commands_winner_under_another_objective(command):
    """This objective prefers to leave less, so the plan with the best net benefit among
    those that pay every bill comes second."""
    run = command("couple", "--objective", "min_after_tax_estate")
    winner = run.plans[0]
    assert winner["strategy"] == run.first_on_screen
    richest = max((p for p in run.plans if not p["ruined"]), key=lambda p: p["net_benefit"])
    assert winner["strategy"] != richest["strategy"]
    paid, other = (p["year_by_year"][0]["contributions"] for p in (winner, richest))
    assert paid != other
    assert f"Scenario: {winner['strategy']} |" in _plan(run.page)[0]
    _assert_years_are_the_rows(run.page, winner)


def test_one_adults_plan_shows_what_the_ranked_plan_contributes(command):
    run = command("one adult")
    winner = run.plans[0]
    assert winner["strategy"].startswith("tfsa")
    year_2027 = winner["year_by_year"][1]["contributions"]["primary_tfsa"]
    assert year_2027 > 0
    _, _, shown, *_ = _rows_of(run.page, "TFSA (Primary)")
    assert shown[1] == _money(year_2027)


def test_one_adults_plan_has_no_spouse(command):
    text, _ = _plan(command("one adult").page)
    assert "TFSA (Primary)" in text
    assert "spous" not in text.lower()


def test_the_plan_shows_no_contribution_room(command):
    """The results don't record it (#860)."""
    assert "room" not in _plan(command("one adult").page)[0].lower()


def test_money_paid_into_an_fhsa_is_in_the_plan(command):
    run = command("couple", "--objective", "min_after_tax_estate")
    plan, = (p for p in run.plans if p["strategy"] == "fhsa")
    year, = plan["year_by_year"]
    paid = year["contributions"]["fhsa"]
    assert paid > 0
    held = _money(year["primary_fhsa"] + year["spouse_fhsa"])
    shown = _rows_of(HtmlReport([plan], run.cfg).render(), "FHSA")
    assert [cells[:3] for cells in shown] == [
        ["FHSA", _money(paid)], ["FHSA", _money(paid), held]]


def test_a_missing_fhsa_balance_stops_the_report(command):
    run = command("couple", "--objective", "min_after_tax_estate")
    plan = copy.deepcopy(next(p for p in run.plans if p["strategy"] == "fhsa"))
    del plan["year_by_year"][0]["primary_fhsa"]
    with pytest.raises(MissingReportField) as stopped:
        HtmlReport([plan], run.cfg).render()
    assert stopped.value.field == "primary_fhsa"


def test_the_plan_only_says_what_the_results_say(command):
    """This winner spreads its RRSP deductions over the years."""
    run = command("shipped")
    text, _ = _plan(run.page)
    assert run.plans[0]["deduct_later"]
    assert "RRSP Deduction: Spaced over years" in text
    assert [said for said in _SAID_OF_EVERYONE if said in text] == []


# ── what the plan borrows, and rows the commands' own functions return ──────

@pytest.fixture(scope="module")
def household():
    return input_contract.to_internal_config(_doc(until_age=50, heloc=True))


def _optimize(cfg, plan=None, **options):
    """The rows as optimize.py reports them: it adds the refinance to each."""
    rows = run_optimization(cfg, overlay=plan, **options)
    for row in rows:
        row["cash_out"] = plan.cash_out if plan else 0.0
        row["ltv"] = plan.ltv if plan else 0.5
    return rows


def _page(cfg, rows):
    return HtmlReport(rows, cfg).render()


def test_a_drawn_line_is_ready_to_invest(household):
    rows = _optimize(household, draw_fraction_options=[0.5])
    margin = household["property"]["margin_available"]
    assert margin > 0 and rows[0]["draw_fraction"] == 0.5
    page = _page(household, rows)
    assert _ready_to_invest(page) == _money(margin / 2)
    _assert_years_are_the_rows(page, rows[0])


def test_a_row_without_a_drawn_amount_is_not_guessed(household):
    rows = _optimize(household)
    rows[0].pop("line_draw", None)
    assert _ready_to_invest(_page(household, rows)) == "Not available"


@pytest.mark.parametrize("command_name", ["optimize", "simulate"])
@pytest.mark.parametrize("draw", [0.0, 0.5])
def test_a_refinance_and_a_draw_are_what_the_engine_invested(
        household, command_name, draw, monkeypatch):
    """The refinance uses up part of the line, so half of the line is half of what is
    left. The amount invested is read from the engine, not worked out here."""
    invested = []
    run = FamilySimulation.run

    def spy(self, *args, **kwargs):
        invested.append((self.lump_sum, self.line_draw))
        return run(self, *args, **kwargs)

    monkeypatch.setattr(FamilySimulation, "run", spy)
    home, cash_out = household["property"], 10_000
    assert home["margin_available"] > cash_out
    plan = ScenarioOverlay(
        label="Both", cash_out=cash_out, draw_fraction=draw,
        ltv=(home["mortgage_balance"] + cash_out) / home["house_value"],
        mortgage_rate=home["mortgage_rate"], refinance_amortization_years=20)
    if command_name == "optimize":
        rows = _optimize(household, plan, draw_fraction_options=[draw])
    else:
        rows = [simulate.evaluate_overlay(household, plan)]
    (total, drawn), = set(invested)
    assert total == cash_out + drawn
    assert (drawn > 0) == (draw > 0)
    assert _ready_to_invest(_page(household, rows)) == _money(total)
    assert rows[0].get("line_draw") == pytest.approx(drawn)


def test_the_plans_name_is_shown_as_typed(household):
    """The label comes from the household's document, so it can hold anything."""
    rows = _optimize(household)
    rows[0]["label"] = "Rent <b>& save</b> &amp; wait"
    assert f"Scenario: {rows[0]['label']} |" in _plan(_page(household, rows))[0]


def test_money_in_a_spouses_account_is_shown_even_without_a_spouse(command, household):
    """The page leaves these accounts out for one adult. It must not hide money if the
    results have some there."""
    rows = _optimize(household)
    assert rows[0]["year_by_year"][0]["spouse_tfsa"] > 0
    _assert_years_are_the_rows(_page(command("one adult").cfg, rows), rows[0])


def test_money_that_comes_after_the_years_shown_adds_no_row(command):
    """The page shows ten years. Here an FHSA first holds money in year 11."""
    run = command("one adult")
    plan = copy.deepcopy(run.plans[0])
    years = (plan["year_by_year"] * 10)[:10]
    plan["year_by_year"] = [*years, {**years[-1], "primary_fhsa": 8_000.0}]
    assert _rows_of(_page(run.cfg, [plan]), "FHSA") == []


def test_a_plan_of_one_year_is_titled_year_1(household):
    rows = _optimize(household)
    rows[0]["year_by_year"] = rows[0]["year_by_year"][:1]
    assert "Year 1 — Contributions and Balances" in _plan(_page(household, rows))[0]


def test_a_run_without_yearly_results_says_so(household):
    rows = _optimize(household, include_year_by_year=False)
    assert not rows[0]["year_by_year"]
    page = _page(household, rows)
    assert _NO_YEARS in _plan(page)[0]
    assert not [account for account in _ACCOUNTS if _rows_of(page, account)]
    assert _NO_YEARS not in _page(household, _optimize(household))


@pytest.fixture(scope="module")
def compared(household):
    """Two plans of compare-scenarios that borrow nothing, ranked as the command does."""
    plans = [p for p in simulate.build_all_overlays(household, discover_anchors(household))
             if not p["overlay"].cash_out and not p["overlay"].draw_fraction][:2]
    assert len(plans) == 2
    return [row.result for row in rank_results(
        [simulate.evaluate_overlay(household, p["overlay"], p["strategy_alloc"])
         for p in plans], MAX_NET_BENEFIT).rows]


def test_compare_scenarios_shows_its_winners_years(household, compared):
    page = _page(household, compared)
    assert f"Scenario: {compared[0]['label']} |" in _plan(page)[0]
    _assert_years_are_the_rows(page, compared[0])


def test_a_plan_that_borrows_nothing_has_no_table_of_loans(household, compared):
    assert _LOANS not in _plan(_page(household, compared))[0]


def test_the_report_runs_without_the_engine(household, tmp_path):
    """The page prints what the run produced, so writing it needs none of the code that
    simulates. Loading the report still loads some of it, through the ranking."""
    rows = _optimize(household)
    (tmp_path / "run.json").write_text(
        json.dumps([rows, household], default=str), encoding="utf-8")
    done = subprocess.run([sys.executable, "-c", """
import importlib.abc, json, sys
from output_plugins import HtmlReport
ENGINE = ("simulation", "scenario_overlay", "strategy", "jurisdiction", "countries")
class NoEngine(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ENGINE:
            raise RuntimeError("the report imported " + name)
for name in [name for name in sys.modules if name.split(".")[0] in ENGINE]:
    del sys.modules[name]
sys.meta_path.insert(0, NoEngine())
with open(sys.argv[1], encoding="utf-8") as f:
    rows, cfg = json.load(f)
print(HtmlReport(rows, cfg).render())
""", str(tmp_path / "run.json")], cwd=_REPO, capture_output=True, text=True, encoding="utf-8",
        timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr[-1500:]
    _assert_years_are_the_rows(done.stdout, rows[0])
