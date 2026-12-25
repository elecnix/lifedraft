"""Issue #625: a good cash check proves nothing when living costs are unknown.

A dated expense, a purchase or a property cost starts the cash check even in a
household that declares no budget. A shortfall found that way is real, because
living costs could only make it worse. A year without one only shows that those
bills were covered, so the reports must keep saying NOT CHECKED.

Each test goes from a household document, through the engine and the ranking row,
to the text that is printed.
"""
import contextlib
import copy
import html
import io
import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
import model_fidelity
import simulate
from countries.canada.rate_model import RatePath, RateStep
from countries.canada.strategies import STRATEGY_BALANCED
import sweep
from optimize import _apply_income_scenario, evaluate_strategy_with_simulation
from output_plugins import (
    HtmlReport, MarkdownReport, TextReport, _print_income_scenario_report,
    _print_structure_report)
from liquidation_waterfall import summarize_solvency
from objective import OBJECTIVES
from ranking import rank_results
from runway import (
    RunwayCurvePoint, RunwayResult, compute_runway, format_curve_point, format_runway,
    worst_runway_summary)
from scenario_discovery import discover_anchors
from simulation import SimulationConfig
from test_issue_625_dated_cash_in_solvency import START, YEAR, _doc, _flow, _policy

RATES = RatePath("flat", [RateStep(0.045, 0, 60)], "fixed")
UNKNOWN = "living costs are not declared"
NOTHING = "nothing to check"
LIMIT = "the costs left out would make the money run out sooner"


def _premium():
    return _policy(1_200, "2090-01-01")


def _cottage():
    return {"id": "cottage_a", "kind": "recreational",
            "owner": {"joint": [{"person": "p1", "pct": 0.5},
                                {"person": "p2", "pct": 0.5}]},
            "value": {"amount": 60_000, "as_of": "2026-06-30"}, "acb": 60_000,
            "designated_principal_residence_years": [],
            "purchase": {"date": f"{YEAR}-05-01", "closing_costs": 2_000}}


def _retired(doc):
    for person, birth in (("p1", "1955-03-14"), ("p2", "1956-09-02")):
        next(p for p in doc["people"] if p["id"] == person)["birth_date"] = birth
    for entry in doc["decisions"]["retirement_age"]:
        entry["candidate_ages"] = [65]


@pytest.fixture
def reports(tmp_path):
    """``run(...)`` -> (ranking rows, console text, the three rendered reports)."""
    def run(*, budget=None, flows=(), policies=(), purchase=False, until_age=50,
            change=None, empty=False, first_scenario_budget=None):
        doc = _doc("yearly", 0.15, until_age, budget)
        doc["cash_flows"] = list(flows)
        doc["estate"]["life_insurance"] = list(policies)
        if purchase:
            doc["properties"].append(_cottage())
        if change:
            change(doc)
        path = tmp_path / "input.json"
        path.write_text(json.dumps(doc))
        cfg = input_contract.load_and_map(str(path))
        rows = []
        for scenario in discover_anchors(cfg)["income"]:
            mapped = _apply_income_scenario(cfg, scenario)
            if first_scenario_budget is not None and not rows:
                mapped = {**mapped, "household_budget": {
                    "living_costs": first_scenario_budget}}
            config = SimulationConfig.from_dict(mapped)
            rows.append({
                **evaluate_strategy_with_simulation(
                    "balanced", STRATEGY_BALANCED, config, RATES),
                "income_scenario_id": scenario["id"], "label": scenario["label"],
                "income_scenario_label": scenario["label"], "ltv": 0.0,
                "cash_out": 0.0})
            if empty:
                rows[-1].update(solvency=summarize_solvency([]),
                                runway=compute_runway([]).to_dict())
        # optimize.main records the worst runway for the model-fidelity section.
        cfg["assumptions"]["runway"] = worst_runway_summary(rows)
        console = io.StringIO()
        with contextlib.redirect_stdout(console):
            _print_income_scenario_report(rows)
        rendered = {cls.__name__: " ".join(cls(rows, cfg, "t").render().split())
                    for cls in (TextReport, HtmlReport, MarkdownReport)}
        return rows, " ".join(console.getvalue().split()), rendered
    return run


def _assert_not_checked(rows, console, rendered, reason):
    assert len(rows) > 1
    for row in rows:
        assert not row["ruined"]
        assert not row["solvency"]["engaged"]
        assert not row["runway"]["engaged"]
    assert "SOLVENCY NOT CHECKED" in console
    assert "RUNWAY NOT CHECKED" in console
    assert console.count("(UNCHECKED)") == len(rows)
    for name, text in {"console": console, **rendered}.items():
        assert "NOT CHECKED" in text, name
        assert reason in text, name
        assert "mo (survives" not in text, name


def test_a_covered_premium_does_not_clear_the_household(reports):
    _assert_not_checked(*reports(policies=[_premium()]), UNKNOWN)


def test_an_empty_projection_is_not_called_checked(reports):
    """Both checks give one reason, and every report prints it."""
    rows, console, rendered = reports(budget=78_000, empty=True)
    empty = "there is no projection to check."
    assert all(row["solvency"]["unchecked_reason"] == empty for row in rows)
    assert all(row["runway"]["unengaged_reason"] == empty for row in rows)
    _assert_not_checked(rows, console, rendered, empty)


def test_a_covered_purchase_does_not_clear_the_household(reports):
    _assert_not_checked(*reports(purchase=True), UNKNOWN)


def test_a_shortfall_that_assets_covered_is_named(reports):
    rows, console, rendered = reports(flows=[_flow(-250_000)])
    _assert_not_checked(rows, console, rendered, UNKNOWN)
    for text in (console, *rendered.values()):
        assert f"In projection year {YEAR - START + 1}, the bills that were checked exceeded the income by $" in text
        assert "and savings or credit covered it" in text


def test_an_expense_that_ruins_the_household_is_reported(reports):
    """The date is a limit: living costs would bring it closer."""
    rows, console, rendered = reports(flows=[_flow(-9_000_000)])
    assert all(row["ruined"] and row["solvency"]["engaged"] for row in rows)
    assert "RUIN (yr 3)" in console
    assert "NOT CHECKED" not in console
    for name, text in {"console": console, **rendered}.items():
        assert LIMIT in text, name
        assert UNKNOWN in text, name
        assert "the true runway is longer" not in text, name
        assert "costs missing)" in text, name
    # Once under the solvency table and once under the runway table.
    assert console.count(LIMIT) == 2 * len(rows)
    for name, text in rendered.items():
        assert "the true runway is shorter" in text, name
    assert "<code>household_budget.annual_living_costs</code>" in rendered["HtmlReport"]


def test_a_ruin_with_known_living_costs_is_not_called_a_limit(reports):
    _, console, rendered = reports(budget=50_000, flows=[_flow(-9_000_000)])
    for name, text in {"console": console, **rendered}.items():
        assert "Runway UNDERSTATES" in text, name
        assert "the true runway is longer" in text, name
        assert LIMIT not in text, name
        assert "costs missing" not in text, name


def test_a_ruin_that_nothing_unchecked_precedes_is_not_called_a_limit(reports):
    """A budget of 0 and a bill in the first year: the years left out come later."""
    rows, console, rendered = reports(budget=0, flows=[_flow(-9_000_000, year=START)])
    assert all(row["solvency"]["first_ruin_year"] == 1 for row in rows)
    for name, text in {"console": console, **rendered}.items():
        assert LIMIT not in text, name
        assert "costs missing" not in text, name
        assert "the true runway is shorter" not in text, name


def test_a_ruin_after_unchecked_years_is_still_called_a_limit(reports):
    """The same budget of 0, with two years before the ruin that had no bill. A guard:
    leaving out the years after a ruin must not lose the ones before it."""
    rows, console, rendered = reports(budget=0, flows=[_flow(-9_000_000)])
    assert all(row["solvency"]["first_ruin_year"] == 3 for row in rows)
    for name, text in {"console": console, **rendered}.items():
        assert "2 of the 3 projection years up to the ruin were not checked" in text, name
        assert LIMIT in text, name
        assert "costs missing)" in text, name


def test_a_shortfall_after_the_ruin_is_not_called_covered(reports):
    """The household saves again after the ruin, and pays the second bill with it."""
    rows, _, _ = reports(flows=[_flow(-9_000_000), _flow(-250_000, year=YEAR + 8)],
                         until_age=60)
    for row in rows:
        assert any(y["solvency_shortfall"] > 0 and not y["ruined"]
                   for y in row["year_by_year"])
        assert UNKNOWN in row["solvency"]["unchecked_reason"]
        assert "covered it" not in row["solvency"]["unchecked_reason"]


def test_the_structure_table_names_whose_shortfall_it_quotes(reports, capsys):
    structures = []
    for name, amount in (("A", -300_000), ("B", -250_000)):
        row = copy.deepcopy(reports(flows=[_flow(amount)])[0][0])
        structures.append({
            **row, "structure_id": name, "structure_label": f"Structure {name}",
            "structure_basis_id": "b", "structure_basis_label": "basis",
            "structure_basis_cash_out": 0, "structure_basis_ltv": 0.5,
            "draw_fraction": 0.0, "deduct_later": False})
    _print_structure_report(structures)
    text = capsys.readouterr().out
    for row in structures:
        assert (f"Some costs were not checked for {row['structure_label']} -- "
                f"{row['solvency']['unchecked_reason']}") in text


def test_a_ruin_in_one_scenario_does_not_hide_the_others(reports):
    # Every scenario is ruined from 669,000, and none below 658,000.
    rows, console, rendered = reports(flows=[_flow(-664_000, year=START + 1)])
    unchecked = [row["label"] for row in rows if not row["solvency"]["engaged"]]
    assert 0 < len(unchecked) < len(rows)
    for name, text in {"console": console, **rendered}.items():
        for label in unchecked:
            assert f"{label}: NOT CHECKED" in text, (name, label)
    assert console.count(": NOT CHECKED") == 2 * len(unchecked)


def test_a_fully_checked_scenario_keeps_its_caveat_beside_an_unchecked_one(reports):
    rows, console, rendered = reports(first_scenario_budget=40_000)
    assert rows[0]["runway"]["engaged"] and not rows[0]["runway"]["unengaged_reason"]
    assert not rows[1]["runway"]["engaged"]
    for name, text in {"console": console, **rendered}.items():
        assert f"{rows[1]['label']}: NOT CHECKED" in text, name
        assert "Runway UNDERSTATES reality where no cost was left out" in text, name


def test_no_caveat_says_the_runway_is_longer_when_costs_are_missing(reports):
    rows, console, rendered = reports(flows=[_flow(-9_000_000)])
    assert all(row["runway"]["unengaged_reason"] for row in rows)
    for name, text in {"console": console, **rendered}.items():
        assert LIMIT in text, name
        assert "Runway UNDERSTATES reality" not in text, name


def test_scenarios_that_share_a_label_each_keep_their_note(reports):
    def change(doc):
        for scenario in doc["decisions"]["income"]:
            scenario["label"] = "Same"
    rows, _, rendered = reports(flows=[_flow(-664_000, year=START + 1)], change=change)
    ruined = sum(row["ruined"] for row in rows)
    assert 0 < ruined < len(rows)
    text = rendered["MarkdownReport"]
    assert text.count(f"Same: {LIMIT}") == ruined
    assert text.count(": NOT CHECKED") == len(rows) - ruined


def test_a_note_prints_a_label_with_special_characters_as_typed(reports):
    """Field names in the same note still print as code."""
    def change(doc):
        for scenario in doc["decisions"]["income"]:
            scenario["label"] = "Pay < rent & *fees*"
    _, _, rendered = reports(flows=[_flow(-9_000_000)], change=change)
    text = rendered["HtmlReport"]
    assert f"Pay &lt; rent &amp; *fees*: {LIMIT}" in text
    assert "<code>household_budget.annual_living_costs</code>" in text
    text = rendered["MarkdownReport"]
    assert rf"- Pay &lt; rent & \*fees\*: {LIMIT}" in text
    assert "(`household_budget.annual_living_costs`)" in text


def test_a_finding_with_special_characters_prints_as_typed(reports, monkeypatch):
    finding = "`a_field` is < 5 & > 2"
    monkeypatch.setattr(model_fidelity.Approximation, "findings_for", lambda *_: [finding])
    _, _, rendered = reports()
    assert "<code>a_field</code> is &lt; 5 &amp; &gt; 2" in rendered["HtmlReport"]


def test_a_single_figure_says_that_costs_are_missing():
    """The shock-date curve and a sweep's ruin cell print no reason beside them."""
    ruin = RunwayResult(engaged=True, runway_months=66.0,
                        runway_months_bracket=(64.0, 76.0), unengaged_reason=UNKNOWN)
    assert format_runway(ruin.to_dict()) == "~66 mo [64-76] (interp, costs missing)"
    point = RunwayCurvePoint(date(2027, 1, 1), 66.0, (64.0, 76.0), None, None, True, UNKNOWN)
    assert format_curve_point(point) == ("~66 mo (interp, costs missing)", "[64-76]")
    row = {"plan_solvency_engaged": True, "plan_ruined": True, "plan_first_ruin_year": 7,
           "plan_solvency_unchecked_reason": UNKNOWN}
    assert sweep._ruined_cell(row, "plan") == "YES (yr 7, costs missing)"
    row["plan_solvency_unchecked_reason"] = None
    assert sweep._ruined_cell(row, "plan") == "YES (yr 7)"


def test_a_bill_in_a_retired_year_does_not_hide_the_missing_budget(reports):
    _, console, _ = reports(flows=[_flow(-20_000, year=2050)], until_age=75)
    assert "29 of 30 projection years were not checked" in console
    assert "`household_budget.annual_living_costs`" in console


def test_a_declared_budget_of_zero_is_a_declared_budget(reports):
    rows, console, _ = reports(budget=0, policies=[_premium()])
    assert all(row["solvency"]["engaged"] for row in rows)
    assert "NOT CHECKED" not in console
    assert "(UNCHECKED)" not in console


def test_a_budget_of_zero_does_not_clear_the_years_without_a_bill(reports):
    """Debt payments of those years were never compared with the income."""
    rows, console, _ = reports(budget=0, policies=[_policy(1_200, "2028-06-30")])
    assert not any(row["solvency"]["engaged"] for row in rows)
    assert "projection years were not checked" in console
    assert UNKNOWN not in console


def test_no_bill_at_all_says_there_was_nothing_to_check(reports):
    rows, console, rendered = reports()
    _assert_not_checked(rows, console, rendered, NOTHING)
    assert UNKNOWN not in console


def test_a_budget_of_zero_alone_is_not_called_undeclared(reports):
    rows, console, rendered = reports(budget=0)
    _assert_not_checked(rows, console, rendered, "no declared working-life costs above zero")
    assert UNKNOWN not in console


@pytest.mark.parametrize("declared", [True, False])
def test_the_retirement_target_is_a_known_living_cost(reports, declared):
    """Retired from the first year, with the target declared or by default."""
    def change(doc):
        _retired(doc)
        if not declared:
            doc["assumptions"]["retirement"]["spending_target"] = None
    rows, console, _ = reports(policies=[_premium()], until_age=80, change=change)
    assert all(row["solvency"]["engaged"] for row in rows)
    assert "SOLVENCY NOT CHECKED" not in console


def test_a_retirement_target_does_not_clear_the_working_years(reports):
    rows, console, _ = reports(policies=[_premium()], until_age=75)
    assert not any(row["solvency"]["engaged"] for row in rows)
    assert UNKNOWN in console


PAY = "so your pay wasn't counted to pay the $40,000 that a property's sale"


def _sale_40_000_short(doc):
    """A cottage worth 100,000 owes 140,000, and little is saved."""
    owner = doc["properties"][0]["owner"]
    for account in doc["accounts"]:
        account["balance"]["amount"] = 0
        if account["kind"] == "non_reg":
            account["acb"] = 0
    del doc["assumptions"]["emergency_reserve"]
    doc["liabilities"] = [d for d in doc["liabilities"] if d["kind"] == "mortgage"]
    doc["assumptions"].update(savings_rate=0.0, salary_growth=0.0)
    doc["decisions"]["income"] = [{"id": s, "label": s, "overrides": []} for s in ("one", "two")]
    doc["properties"].append({
        "id": "cottage", "owner": owner, "kind": "recreational",
        "value": {"amount": 100_000, "as_of": doc["as_of"]}, "acb": 100_000,
        "designated_principal_residence_years": [],
        "sale": {"date": f"{YEAR}-06-30", "selling_costs": 0}})
    doc["liabilities"].append({
        "id": "cottage_mortgage", "owner": owner, "kind": "mortgage",
        "balance": {"amount": 140_000, "as_of": doc["as_of"]}, "rate": 0.0,
        "rate_type": "fixed", "amortization": {"years": 25, "payment_monthly": 0},
        "renewal_date": "2036-01-01", "term_start_date": "2026-01-01",
        "collateral": "cottage"})


def test_a_ruin_says_that_the_pay_was_not_counted(reports, capsys):
    """Issue #645: the pay is larger than the bill of the sale, but nobody knows what is
    left of it. So the costs left out don't have to make things worse here."""
    rows, console, rendered = reports(change=_sale_40_000_short)
    for row in rows:
        year = row["year_by_year"][YEAR - START]
        assert row["ruined"] and year["after_tax_income"] > 100_000
    simulate._print_top_plan_warning(rank_results(rows, OBJECTIVES["max_net_benefit"]))
    for name, text in {"console": console, "simulate": " ".join(capsys.readouterr().out.split()),
                       **rendered}.items():
        text = html.unescape(text)
        for said in ("your living costs aren't in the document", PAY,
                     "Add them to get a firm answer."):
            assert said in text, name
        for wrong in (LIMIT, "Some costs were", "the true runway is shorter"):
            assert wrong not in text, name


def test_the_pay_counts_once_living_costs_are_declared(reports, capsys):
    rows, console, rendered = reports(change=_sale_40_000_short, budget=60_000)
    assert not any(row["ruined"] for row in rows)
    simulate._print_top_plan_warning(rank_results(rows, OBJECTIVES["max_net_benefit"]))
    for text in (console, capsys.readouterr().out, *rendered.values()):
        assert "your pay wasn't counted" not in html.unescape(text)
