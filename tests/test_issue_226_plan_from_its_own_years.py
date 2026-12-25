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
from optimize import run_optimization
from output_plugins import HtmlReport
from report_fields import MissingReportField
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from test_compare_scenarios_ranking import _INCOME_FIRST, _doc, compare  # noqa: F401
from test_issue_774_every_account_in_the_estate import GIC, account, with_accounts
from test_issue_899_nadult_accumulators import _add_accumulator_adult

_REPO = Path(__file__).resolve().parents[1]
# Each account in the plan: its key in a year's contributions, and its balance.
_ACCOUNTS = {
    "RRSP (Primary)": ("primary_rrsp", "primary_rrsp"),
    "RRSP (Spousal)": ("spousal_rrsp", "spousal_rrsp"),
    "RRSP (Spouse)": ("spouse_rrsp", "spouse_rrsp"),
    "TFSA (Primary)": ("primary_tfsa", "primary_tfsa"),
    "TFSA (Spouse)": ("spouse_tfsa", "spouse_tfsa"),
    "RESP": ("resp", "resp_balance"),
    "Non-registered": ("non_reg", "non_reg_balance")}
# The money held outside those accounts, by label. Only listed when there is some.
_POTS = {
    "Borrowed again to invest": "sm_investment_balance",
    "LIRA": "lira_balance",
    "LIF": "lif_balance",
    "Emergency reserve": "emergency_reserve_balance",
    "Deposit": "deposit_product_balance"}
_NO_YEARS = "This run kept no yearly results"
_LOANS = "Sources & Uses of Funds"
_DASH = "A dash means that the plan pays no new money in there."
_OWN_ROW = ("The emergency reserve and a deposit have their own row, so an account that contains "
            "one is shown without it.")
# What the plan used to say of every household, whatever its results.
_SAID_OF_EVERYONE = ("deduct now", "deduct immediately", "lower MTR", "HELOC investment",
                     "Refund applied to HELOC paydown", "80% LTV")


def _card(page):
    return page.split("Execution Plan", 1)[1].split('<div class="card">', 1)[0]


def _cells(markup):
    rows = [[html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
             for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", markup, re.S)]
    return [row for row in rows if row]


def _plan(page):
    """The Execution Plan as the reader sees it, and the cells of its table rows."""
    card = _card(page)
    return html.unescape(re.sub(r"<[^>]+>", "", card)), _cells(card)


def _money(amount):
    return f"${amount:,.0f}"


def _rows_of(page, account):
    """The account's row in the Year 1 table, then in each yearly table."""
    return [cells for cells in _plan(page)[1] if cells[0] == account]


def _not_listed(page, plan):
    """Year by year, what the household owns and the page doesn't list, in dollars.

    The balances are read from the page, whatever their labels, and compared with the
    engine's own total. That total also has the equity in properties other than the home,
    so these households have none. Each amount shown can be half a dollar off."""
    gaps = {}
    for table, year in zip(_card(page).split("<h4")[1:], plan["year_by_year"][:10], strict=True):
        held = [float(cells[2].replace("$", "").replace(",", "")) for cells in _cells(table)]
        gap = year["total_assets"] - sum(held)
        if abs(gap) > 0.5 * len(held):
            gaps[year["year"]] = round(gap)
    return gaps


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
    assert [float(shown.replace(",", "")) for shown in re.findall(r"SM interest \$([\d,]+)", text)
            ] == [round(year["readvance_interest"]) for year in years]


def _ready_to_invest(page):
    return next(cells[1] for cells in _plan(page)[1]
                if cells[-1] == "Ready to invest, before fees")


# ── family-optimize, from the household's document to the page ──────────────

def _shipped_example():
    """It compares three job choices. The first plan isn't Balanced, borrows its repaid
    principal again, and holds a LIRA and an emergency reserve."""
    with open(_REPO / "examples/lifedraft/minimal-two-adult/input.json", encoding="utf-8") as f:
        return json.load(f)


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


def test_the_balances_listed_add_up_to_everything_the_household_owns(command):
    run = command("shipped")
    first = run.plans[0]["year_by_year"][0]
    assert [pot for pot, key in _POTS.items() if first[key] > 0] == [
        "Borrowed again to invest", "LIRA", "Emergency reserve"]
    assert _not_listed(run.page, run.plans[0]) == {}


def test_year_1s_total_has_the_money_borrowed_again(command):
    run = command("shipped")
    first = run.plans[0]["year_by_year"][0]
    assert first["sm_readvanced"] > 0
    paid = sum(first["contributions"].values()) + first["sm_readvanced"]
    (_, shown), = _rows_of(run.page, "Total")
    assert shown == _money(paid)


def test_the_plan_names_its_job_choice_when_there_are_several(command):
    run = command("shipped")
    winner = run.plans[0]
    assert len({plan["income_scenario_label"] for plan in run.plans}) == 3
    assert (f"Scenario: {winner['strategy']} | Job choice: {winner['income_scenario_label']} |"
            in _plan(run.page)[0])
    assert "Job choice" not in _plan(command("one adult").page)[0]


def test_an_undrawn_line_is_not_ready_to_invest(command):
    run = command("shipped")
    winner = run.plans[0]
    assert run.cfg["property"]["margin_available"] > 0 and winner["cash_out"] > 0
    assert winner["draw_fraction"] == 0
    again = winner["year_by_year"][0]["sm_readvanced"]
    assert _ready_to_invest(run.page) == _money(winner["cash_out"] + again)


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


def test_a_pot_that_holds_nothing_has_no_row(command):
    page = command("one adult").page
    assert [pot for pot in _POTS if _rows_of(page, pot)] == []
    text, _ = _plan(page)
    assert _DASH not in text and _OWN_ROW not in text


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


def test_the_page_does_not_claim_to_name_everything_that_changes_a_balance(command):
    """Money can also come from a sale, a collapsed RESP or a forced withdrawal."""
    text, _ = _plan(command("one adult").page)
    assert ("Other things change the balance too, such as growth, withdrawals, grants, "
            "tax refunds and the proceeds of a sale.") in text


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


def _borrowed_again(row):
    return row["year_by_year"][0]["sm_readvanced"]


def _holding(pot):
    """A household that holds money in this pot and in no other: its document, and what
    the plan takes. It lasts one year. Nothing grows, except where the plan borrows again:
    that is only a choice when investing returns more than the loan costs."""
    takes = {}
    if pot == "LIRA":
        doc = with_accounts(account("lira", "p2", 40_000))
    elif pot == "LIF":
        # One that is converted in the first year. That year forces nothing out.
        lira = account("lira", "p2", 40_000)
        lira["lira"]["conversion_date"] = "2026-01-01"
        doc = with_accounts(lira)
    elif pot == "Emergency reserve":  # one month of 60,000 a year
        doc = with_accounts(reserve_in="p1_tfsa")
    else:
        doc = with_accounts()
        if pot == "Deposit":
            pool, = (a for a in doc["accounts"] if a["kind"] == "non_reg")
            pool["balance"]["amount"] = pool["acb"] = 60_000
            takes["deposit_product"] = GIC
        else:
            doc["liabilities"] = [debt for debt in _shipped_example()["liabilities"]
                                  if debt["kind"] in ("mortgage", "heloc")]
            doc["assumptions"]["return_model"]["rate"] = 0.06
    doc["decisions"]["horizon"]["until_age"] = 46
    return doc, takes


@pytest.mark.parametrize("pot", _POTS)
def test_each_pot_that_holds_money_is_listed(pot):
    doc, takes = _holding(pot)
    cfg = {**input_contract.to_internal_config(doc), **takes}
    borrows = pot == "Borrowed again to invest"
    plan = next(row for row in _optimize(cfg) if row["readvanceable_mortgage"] is borrows)
    year, = plan["year_by_year"]
    assert [name for name, key in _POTS.items() if year[key] > 0] == [pot]
    page = _page(cfg, [plan])
    assert _not_listed(page, plan) == {}
    # Only the first pot takes new money.
    paid = _money(year["sm_readvanced"]) if borrows else "—"
    assert _rows_of(page, pot) == [[pot, paid], [pot, paid, _money(year[_POTS[pot]])]]
    text, _ = _plan(page)
    assert (_OWN_ROW in text) is (pot in ("Emergency reserve", "Deposit"))
    assert (_DASH in text) is not borrows


def test_the_accounts_of_the_rest_of_the_family_are_said_to_be_missing():
    """They aren't in the couple's total either. Only those with money are named."""
    def missing(cfg, rows):
        return re.findall(r"The accounts of .*? aren't listed\.", _plan(_page(cfg, rows))[0])

    doc = with_accounts()
    doc["decisions"]["horizon"]["until_age"] = 46
    couple = input_contract.to_internal_config(doc)
    family = input_contract.to_internal_config(_add_accumulator_adult(doc))
    rows, with_adult = _optimize(couple), _optimize(family)
    assert missing(couple, rows) == []
    assert missing(family, with_adult) == ["The accounts of other adults aren't listed."]
    for plan in (rows[0], with_adult[0]):
        plan["year_by_year"][0]["child_accounts"][0]["tfsa_balance"] = 5_000.0
    assert missing(couple, rows) == ["The accounts of children aren't listed."]
    assert missing(family, with_adult) == [
        "The accounts of children and of other adults aren't listed."]


def test_a_drawn_line_is_ready_to_invest(household):
    rows = _optimize(household, draw_fraction_options=[0.5])
    margin = household["property"]["margin_available"]
    assert margin > 0 and rows[0]["draw_fraction"] == 0.5
    page = _page(household, rows)
    assert _ready_to_invest(page) == _money(margin / 2 + _borrowed_again(rows[0]))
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
    left. The amount invested is read from the engine, not worked out here. The principal
    that a plan borrows again comes on top."""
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
    assert _ready_to_invest(_page(household, rows)) == _money(total + _borrowed_again(rows[0]))
    assert rows[0].get("line_draw") == pytest.approx(drawn)


def test_the_money_borrowed_is_shown_before_the_fees_it_pays(household):
    home, cash_out, fee = household["property"], 10_000, 1_000
    plan = ScenarioOverlay(
        label="Refinance", cash_out=cash_out, mortgage_rate=home["mortgage_rate"],
        ltv=(home["mortgage_balance"] + cash_out) / home["house_value"],
        refinance_amortization_years=20)
    charged = {**household, "property": {**home, "transaction_cost_year0": fee}}
    free, paying = (next(row for row in _optimize(cfg, plan) if not row["readvanceable_mortgage"])
                    for cfg in (household, charged))
    invested, less = (sum(row["year_by_year"][0]["contributions"].values())
                      for row in (free, paying))
    assert invested - less == pytest.approx(fee)
    assert _ready_to_invest(_page(charged, [paying])) == _money(cash_out)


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


def test_compare_scenarios_shows_its_winners_years(compare):  # noqa: F811
    """The real command, under an objective whose winner isn't the best net benefit."""
    run = compare(html=True, **_INCOME_FIRST)
    winner = run.json["results"][0]
    assert winner["net_benefit"] < max(row["net_benefit"] for row in run.json["results"])
    assert f"\n  1   {winner['label'][:50]}" in run.printed
    assert f"Scenario: {winner['label']} |" in _plan(run.html)[0]
    _assert_years_are_the_rows(run.html, winner)


@pytest.fixture(scope="module")
def undrawn(household):
    """A plan of compare-scenarios without a refinance or a draw, for each answer to
    "does it borrow its repaid principal again?"."""
    plans = [p for p in simulate.build_all_overlays(household, discover_anchors(household))
             if not p["overlay"].cash_out and not p["overlay"].draw_fraction]
    return {again: simulate.evaluate_overlay(household, plan["overlay"], plan["strategy_alloc"])
            for again in (False, True)
            for plan in [next(p for p in plans if p["overlay"].use_readvanceable is again)]}


def test_a_plan_that_borrows_nothing_has_no_table_of_loans(household, undrawn):
    assert _borrowed_again(undrawn[False]) == 0
    assert _LOANS not in _plan(_page(household, [undrawn[False]]))[0]


def test_a_plan_that_only_borrows_again_has_a_table_of_loans(household, undrawn):
    again = _borrowed_again(undrawn[True])
    assert again > 0
    page = _page(household, [undrawn[True]])
    assert _LOANS in _plan(page)[0]
    assert [cells[:2] for cells in _rows_of(page, "Repaid Principal Borrowed Again")] == [
        ["Repaid Principal Borrowed Again", _money(again)]]
    assert _ready_to_invest(page) == _money(again)


def test_money_borrowed_again_is_not_guessed_without_yearly_results(household, undrawn):
    page = _page(household, [{**undrawn[True], "year_by_year": []}])
    assert _ready_to_invest(page) == "Not available"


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
