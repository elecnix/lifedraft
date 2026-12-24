"""``compare-scenarios`` for a household with no home, or no mortgage (issue #595).

Each household is the small one of ``test_compare_scenarios_ranking`` with its
property and debts changed, and the command runs as a person runs it, in its own
process. All figures are fabricated round numbers.
"""
import copy
import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import config_access
import input_contract
import simulate
from contract_errors import ContractAdaptationError, ContractValidationError
from output_plugins import HtmlReport, JsonReport, MarkdownReport, TextReport
from report_fields import MissingReportField
from scenario_discovery import discover_anchors
from test_compare_scenarios_ranking import _doc
from test_issue_899_nadult_accumulators import _add_accumulator_adult

_NO_HOME = "The household doesn't own its home."
_REFINANCES = [
    {"id": "stay", "label": "Keep things as they are", "cash_out": 0, "amortization_years": 20},
    {"id": "borrow", "label": "Take out $50k", "cash_out": 50_000, "amortization_years": 20},
]


def _household(*, home=True, mortgage=False, rental_mortgage=None, refinances=_REFINANCES,
               heloc=False):
    doc = _doc(until_age=50, heloc=heloc)
    house, = doc["properties"]
    loan, = (debt for debt in doc["liabilities"] if debt["kind"] == "mortgage")
    if not home:
        doc["properties"] = []
    if not mortgage:
        doc["liabilities"].remove(loan)
    if rental_mortgage is not None:
        doc["properties"].append({**copy.deepcopy(house), "id": "rental", "kind": "rental",
                                  "value": {"amount": 400_000, "as_of": "2026-06-30"},
                                  "acb": 400_000, "designated_principal_residence_years": []})
        doc["liabilities"].append({**loan, "collateral": "rental", "balance": {
            "amount": rental_mortgage, "as_of": "2026-06-30"}})
    doc["decisions"]["mortgage"]["refinance_options"] = refinances
    return doc


def _renter():
    doc = _household(home=False)
    doc["decisions"]["mortgage"]["structure_options"] = [
        {"id": "whole", "label": "All in one loan", "revolving_share": 0.0}]
    return doc


def _alone(value):
    """The document without its second adult, whose accounts and debts go too."""
    if isinstance(value, dict):
        if "joint" in value:
            return "p1"
        kept = {key: _alone(item) for key, item in value.items()}
        for heir in ("beneficiary", "successor_holder"):
            if kept.get(heir) == "p2":
                kept[heir] = None
        return kept
    if isinstance(value, list):
        kept = [_alone(item) for item in value]
        return [item for item in kept if 'p2"' not in json.dumps(item)]
    return value


def _landlord():
    """Rents the home it lives in and owes a mortgage on a property it lets."""
    doc = _household(home=False, rental_mortgage=200_000)
    doc["decisions"]["mortgage"]["structure_options"] = [
        {"id": "whole", "label": "All in one loan", "revolving_share": 0.0}]
    return doc


def _landlord_with_line():
    """Rents the home it lives in, and has a home-equity line on its rental."""
    doc = _household(home=False, rental_mortgage=200_000, heloc=True)
    line, = (debt for debt in doc["liabilities"] if debt["kind"] == "heloc")
    line["collateral"] = "rental"
    return doc


def _no_declared_rate(doc):
    doc["decisions"]["mortgage"]["renewal_options"] = []
    return doc


_HOUSEHOLDS = {
    "renter": _renter,
    "renter_no_option": lambda: _household(home=False, refinances=[]),
    "landlord": _landlord,
    "outright": _household,
    "landlord_with_line": _landlord_with_line,
    "outright_no_option": lambda: _no_declared_rate(_household(refinances=[])),
    "outright_no_rate": lambda: _no_declared_rate(_household()),
    "outright_with_line": lambda: _household(heloc=True),
    "single_renter": lambda: _alone(_household(home=False)),
    "single_owner": lambda: _alone(_household(mortgage=True)),
    "mortgaged_no_option": lambda: _household(mortgage=True, refinances=[]),
}


@pytest.fixture(scope="module")
def command(tmp_path_factory):
    """Run the command once per household and flags."""
    runs = {}

    def run(household, *flags):
        key = (household, flags)
        if key not in runs:
            out = tmp_path_factory.mktemp(household)
            source = out / "input.json"
            source.write_text(json.dumps(_HOUSEHOLDS[household]()))
            process = subprocess.run(
                [sys.executable, simulate.__file__, "--input", str(source),
                 "--csv", str(out / "r.csv"), "--json", str(out / "r.json"),
                 "--html", str(out / "r.html"), *flags],
                cwd=out, env={**os.environ, "HOME": str(out)}, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=300)
            assert process.returncode == 0, process.stderr[-1500:]
            with open(out / "r.csv", newline="") as f:
                table = list(csv.DictReader(f))
            runs[key] = SimpleNamespace(
                printed=process.stdout, csv=table, labels=[row["label"] for row in table],
                rows=json.loads((out / "r.json").read_text())["results"],
                html=(out / "r.html").read_text(encoding="utf-8"),
                cfg=input_contract.load_and_map(str(source)))
        return runs[key]

    return run


# ── a household with no home ────────────────────────────────────────────────

def test_command_ranks_plans_without_a_home(command):
    assert len(command("renter").csv) > 1


def test_optimize_command_ranks_plans_without_a_home(command):
    searched = command("renter", "--optimize")
    assert "This household doesn't own its home,\n     so there is nothing to search." in (
        searched.printed)
    assert len(searched.labels) > 1
    assert searched.labels == command("renter").labels


def test_no_output_shows_a_home_the_household_does_not_own(command):
    run = command("renter")
    assert _NO_HOME in run.printed
    for figure in ("House:", "Mortgage: $", "LTV:", "OPTIMAL REFINANCE LEVEL"):
        assert figure not in run.printed
    for anchor in ("mortgage", "refinance", "mortgage_structure"):
        assert f"\n  {anchor}: []\n" in run.printed
    table = run.printed.split("ALL COMBINATIONS", 1)[1]
    plan, = (line for line in table.splitlines() if line.startswith("  1   "))
    assert "—" in plan and "%" not in plan

    assert {row["ltv"] for row in run.csv} == {""}
    assert {(row["ltv"], row["mortgage_rate"]) for row in run.rows} == {(None, None)}

    assert _NO_HOME in run.html
    for figure in ("House Value", "Current Mortgage", "Current Loan-to-Value",
                   "Margin Available", "Refinance Cash-Out", "Min Loan-to-Value",
                   "Existing HELOC Margin", "Optimal Refinance Level", "<td>0.0%</td>"):
        assert figure not in run.html
    assert "<td>—</td>" in run.html


def test_the_other_reports_show_no_home_either(command):
    run = command("renter")
    for report in (TextReport, MarkdownReport):
        page = report(run.rows, run.cfg).render()
        assert _NO_HOME in page and "—" in page
        for figure in ("House $", "House Value", "Current Mortgage", "Margin Available",
                       "Min LTV", "Min Loan-to-Value", "refinance level", "Refinance Level"):
            assert figure not in page

    data = json.loads(JsonReport(run.rows, run.cfg).render())
    for figure in ("house_value", "mortgage_balance", "margin_available", "ltv_current",
                   "cash_out_80", "min_cashout", "min_ltv"):
        assert data["situation"][figure] is None, figure
    assert {best["ltv"] for best in data["category_bests"]} == {None}
    assert data["optimal_refi_level"] == []


def test_the_default_plans_need_no_home(command):
    """``enumerate_overlays`` is the grid that runs when nothing is declared."""
    plans = simulate.enumerate_overlays(command("renter").cfg)
    assert plans
    assert {(plan.cash_out, plan.ltv) for plan in plans} == {(0.0, None)}
    assert not any("Take out" in plan.label or "None" in plan.label for plan in plans)


@pytest.mark.parametrize("cfg", [{}, {"property": {}}, {"property": {"house_value": 0}}])
def test_a_config_with_no_home_value_has_no_home(cfg):
    assert not config_access.owns_home(cfg)
    assert config_access.mortgage_owed(cfg) == 0


def test_options_that_need_a_home_are_named_and_not_ranked(command):
    run = command("renter")
    assert ("Refinance options not offered, because there is no home to refinance: "
            "Keep things as they are, Take out $50k\n") in run.printed
    assert ("Mortgage structure options not offered, because there is no home to "
            "secure it: All in one loan\n") in run.printed
    assert ("Renewal options not offered, because there is no mortgage to renew: "
            "5-year fixed\n") in run.printed
    assert ("Smith Manoeuvre options not offered, because there is no home to borrow "
            "against: Smith Manoeuvre + RRSP deduct-later\n") in run.printed
    assert "DECLARED CANDIDATES REPLACED" not in run.printed
    for label in run.labels:
        assert not any(word in label for word in ("Keep things", "Take out", "Renewal", "None"))
    assert {(row["cash_out"], row["use_readvanceable"]) for row in run.csv} == {("0.0", "False")}


def test_mortgage_rate_sweep_says_there_is_no_rate_to_vary(command):
    run = command("renter", "--mortgage-sensitivity")
    assert "--mortgage-sensitivity has no rate to vary" in run.printed
    assert "MORTGAGE-RATE SENSITIVITY" not in run.printed


@pytest.mark.parametrize("household, home", [
    ("single_renter", _NO_HOME), ("single_owner", "House:    $650,000")])
def test_command_ranks_plans_for_one_adult(command, household, home):
    run = command(household)
    assert run.csv
    assert home in run.printed and "Primary:" in run.printed
    assert "Spouse:" not in run.printed and "Gap:" not in run.printed


def _parent_and_grown_child():
    return _alone(_add_accumulator_adult(_household(home=False)))


def test_a_grown_child_is_not_summed_up_as_a_spouse(tmp_path):
    """The engine still stops for this household (#664), after the summary.
    Once #664 is fixed, this fails on purpose: move the household to
    ``_HOUSEHOLDS`` and check the ranking too."""
    source = tmp_path / "input.json"
    source.write_text(json.dumps(_parent_and_grown_child()))
    process = subprocess.run(
        [sys.executable, simulate.__file__, "--input", str(source),
         "--csv", str(tmp_path / "r.csv")],
        cwd=tmp_path, env={**os.environ, "HOME": str(tmp_path)}, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=300)
    assert process.returncode == 1 and "KeyError: 'ac'" in process.stderr, process.stderr[-1500:]
    assert "Primary:" in process.stdout
    assert "Spouse:" not in process.stdout and "Gap:" not in process.stdout


# ── a household that rents its home and owes a mortgage on another property ──

def test_a_mortgage_on_another_property_is_stated_and_repaid(command):
    run = command("landlord", "--mortgage-sensitivity")
    statement = f"{_NO_HOME} It owes $200,000 on the mortgage of another property."
    assert statement in run.printed and statement in run.html
    assert "MORTGAGE-RATE SENSITIVITY" in run.printed
    assert "Renewal options not offered" not in run.printed
    assert "there is no home to secure it: All in one loan\n" in run.printed
    assert all("Renewal: 5-year fixed" in label for label in run.labels)
    for row in run.rows:
        assert (row["ltv"], row["mortgage_rate"]) == (None, 0.045)
        assert 0 < row["year_by_year"][0]["mortgage_balance"] < 200_000
    assert run.rows[0]["total_debt"] > command("renter").rows[0]["total_debt"]


@pytest.mark.parametrize("rental", [False, True])
@pytest.mark.parametrize("collateral", [None, "principal_residence"])
def test_a_mortgage_that_no_property_secures_is_refused(tmp_path, collateral, rental):
    doc = _household(home=False, rental_mortgage=200_000)
    debt, = (debt for debt in doc["liabilities"] if debt["kind"] == "mortgage")
    debt["collateral"] = collateral
    if not rental:
        doc["properties"] = []
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    with pytest.raises(ContractAdaptationError,
                       match=f"mortgage 'mortgage_main' has collateral {collateral!r}"):
        input_contract.load_and_map(str(source))


def _load(tmp_path, doc):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    return input_contract.load_and_map(str(source))


def test_a_line_on_another_property_can_still_be_borrowed_on(command):
    run = command("landlord_with_line", "--mc", "1")
    assert f"{_NO_HOME} It owes $200,000" in run.printed
    assert "Margin:   $150,000" in run.printed and "Min LTV" not in run.printed
    assert "Smith Manoeuvre options not offered" not in run.printed
    assert {row["use_readvanceable"] for row in run.csv} == {"True", "False"}
    assert {row["ltv"] for row in run.csv} == {""}


@pytest.mark.parametrize("kind", ["mortgage", "heloc"])
def test_a_grown_childs_debt_is_not_the_couples(tmp_path, kind):
    """The child owns the flat and owes the debt on it."""
    doc = _add_accumulator_adult(_landlord_with_line())
    doc["properties"][0]["owner"] = "ac"
    debt, = (debt for debt in doc["liabilities"] if debt["kind"] == kind)
    debt["owner"] = "ac"
    with pytest.raises(ContractAdaptationError,
                       match=rf"{kind} '{debt['id']}' is owed by \['ac'\]"):
        _load(tmp_path, doc)


def test_a_parents_own_mortgage_on_a_childs_flat_is_kept(tmp_path):
    doc = _add_accumulator_adult(_household(home=False, rental_mortgage=200_000))
    doc["properties"][0]["owner"] = "ac"
    debt, = (debt for debt in doc["liabilities"] if debt["kind"] == "mortgage")
    debt["owner"] = "p1"
    assert config_access.mortgage_owed(_load(tmp_path, doc)) == 200_000


def test_a_line_that_no_property_secures_is_refused(tmp_path):
    with pytest.raises(ContractAdaptationError, match="heloc 'heloc_main' has collateral"):
        _load(tmp_path, _household(home=False, heloc=True))


def test_a_mortgage_paid_off_on_a_sold_home_is_accepted(tmp_path):
    doc = _household(home=False, mortgage=True)
    debt, = (debt for debt in doc["liabilities"] if debt["kind"] == "mortgage")
    debt["balance"]["amount"] = 0
    assert config_access.mortgage_owed(_load(tmp_path, doc)) == 0


def test_a_mortgage_must_state_its_collateral(tmp_path):
    doc = _household(home=False, rental_mortgage=200_000)
    debt, = (debt for debt in doc["liabilities"] if debt["kind"] == "mortgage")
    del debt["collateral"]
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    with pytest.raises(ContractValidationError, match="collateral"):
        input_contract.load_and_map(str(source))


def test_a_home_declared_at_zero_is_refused(tmp_path):
    doc = _household()
    doc["properties"][0]["value"]["amount"] = 0
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    with pytest.raises(ContractAdaptationError, match="principal_residence.* declared at \\$0"):
        input_contract.load_and_map(str(source))


# ── a home with no mortgage ─────────────────────────────────────────────────

def test_command_ranks_plans_for_a_home_with_no_mortgage(command):
    run = command("outright")
    assert "House:    $650,000 | Mortgage: $0 | LTV: 0.0%" in run.printed
    assert "New loan:" not in run.printed, "the document declares a renewal rate"
    assert {(row["cash_out"], round(row["ltv"], 4)) for row in run.rows} == {
        (0, 0.0), (50_000, 0.0769)}
    assert {(row["cash_out"], row["ltv"]) for row in run.csv} == {
        ("0", "0.000"), ("50000", "0.077")}


def test_a_new_loan_with_no_declared_rate_says_what_it_is_priced_at(command):
    assert "New loan: priced at 5.00%, a placeholder" in command("outright_no_rate").printed


def test_optimize_command_searches_a_home_with_no_mortgage(command):
    run = command("outright", "--optimize")
    assert "Continuous loan-to-value search" in run.printed
    assert "New loan: priced at 5.00%, a placeholder" in run.printed
    assert {row["ltv"] for row in run.rows if "Current mortgage" in row["label"]} == {0.0}
    assert any("| Refinance to " in label for label in run.labels)


def test_a_line_with_no_mortgage_is_priced_at_its_own_rate(command):
    run = command("outright_with_line", "--mc", "1")
    assert "After-tax HELOC: 5.45%" in run.printed


# ── doing nothing is always a plan ──────────────────────────────────────────

@pytest.mark.parametrize("household", [
    "renter_no_option", "outright_no_option", "mortgaged_no_option"])
def test_doing_nothing_is_ranked_when_no_refinance_is_declared(command, household):
    run = command(household)
    assert run.csv, "no plan was ranked"
    assert {float(row["cash_out"]) for row in run.csv} == {0.0}
    assert "New loan:" not in run.printed, "no plan borrows"


def test_declared_and_discovered_refinances_are_kept_as_they_are(command):
    for household in ("outright", "outright_with_line"):
        cfg = command(household, *(("--mc", "1") if "line" in household else ())).cfg
        assert simulate._discover_plans(cfg) == discover_anchors(cfg)


# ── the report of a household with a home ───────────────────────────────────

def test_report_refuses_a_home_row_with_no_loan_to_value(command):
    run = command("outright")
    row = {key: value for key, value in run.rows[0].items() if key != "ltv"}
    page = HtmlReport([row], run.cfg)
    for render in (page.render, lambda: page._render_result_rows([row])):
        with pytest.raises(MissingReportField, match="ltv"):
            render()


def test_a_mortgaged_homes_loan_to_value_counts_the_mortgage(command):
    run = command("mortgaged_no_option")
    assert {round(row["ltv"], 4) for row in run.rows} == {round(340_000 / 650_000, 4)}
