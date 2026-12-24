"""A refinance is measured against the charge with every dollar the charge
already secures (#657): the mortgage, the balance drawn on the home-equity line,
the room left on that line and a secured line of credit.

The home is worth $650,000, so the charge secures at most $520,000. The household
owes $100,000 on its mortgage and has drawn $350,000 of a $400,000 line: it can
borrow $70,000 more. All figures are made up.
"""
import copy
import json
import os
import re
import sys
from datetime import date

import pytest

import input_contract
import optimize
import output_paths
import simulate
from charge_limits import ChargeLimitExceededError
from scenario_overlay import (ScenarioOverlay, apply_ltv_overlay, apply_overlay,
                              max_refinance_ltv)
from simulation_config import SimulationConfig
from simulation_state import SimState
from trajectory_invariants import InvariantBreachedError, Violation

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")
_HOME = 650_000
_MORTGAGE = 100_000


def _document(*, line=(400_000, 350_000), credit=None, mortgage=_MORTGAGE, refinances=None):
    """The example with this mortgage, and ``line`` as (limit, drawn). ``credit``
    is the limit of its line of credit once the home secures it, and
    ``refinances`` the amounts it declares, none by default."""
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    of_kind = {x["kind"]: x for x in doc["liabilities"]}
    of_kind["mortgage"]["balance"]["amount"] = mortgage
    of_kind["heloc"]["limit"], of_kind["heloc"]["balance"]["amount"] = line
    if credit is not None:
        of_kind["line_of_credit"].update(limit=credit, collateral="principal_residence")
    del doc["decisions"]["mortgage"]["structure_options"]
    doc["decisions"]["horizon"]["until_age"] = 48
    choices = doc["decisions"]["mortgage"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = [
        {"id": f"cash_{amount}", "label": f"Borrow {amount}", "cash_out": amount,
         "amortization_years": 25} for amount in refinances or ()]
    return doc


def _household(**options):
    return input_contract.to_internal_config(_document(**options))


def _through_the_dict(cfg, cash_out):
    """simulate.py's path."""
    return SimulationConfig.from_dict(apply_overlay(cfg, _refinance(cash_out)))


def _through_the_config(cfg, cash_out):
    """The optimizers' path, which names the refinance by its loan-to-value."""
    return apply_ltv_overlay(SimulationConfig.from_dict(cfg),
                             (_MORTGAGE + cash_out) / _HOME,
                             refinance_amortization_years=25)


def _refinance(cash_out):
    return ScenarioOverlay(label="Refinance", cash_out=cash_out, mortgage_rate=0.05,
                           ltv=(_MORTGAGE + cash_out) / _HOME,
                           refinance_amortization_years=25)


both_overlays = pytest.mark.parametrize(
    "refinance", [_through_the_dict, _through_the_config], ids=["dict", "config"])


@both_overlays
@pytest.mark.parametrize("cash_out", [75_000, 90_000, 104_056])
def test_the_drawn_balance_counts_against_the_charge(refinance, cash_out):
    with pytest.raises(ChargeLimitExceededError) as refusal:
        refinance(_household(), cash_out)
    reason = str(refusal.value)
    for amount in (_MORTGAGE + cash_out, 350_000, _MORTGAGE + cash_out + 350_000, 520_000):
        assert f"${amount:,.0f}" in reason


@pytest.mark.parametrize("cash_out", [75_000, 90_000, 104_056])
def test_the_engine_refuses_the_loan_before_it_simulates_it(cash_out):
    """A year of repayments used to bring some of these loans back under the
    charge before anything counted the drawn balance."""
    with pytest.raises(ChargeLimitExceededError):
        simulate.evaluate_overlay(_household(), _refinance(cash_out))


@both_overlays
def test_a_loan_that_fills_the_charge_is_accepted(refinance):
    """The room is counted after the refinance has used it: $50,000 before,
    nothing after."""
    config = refinance(_household(), 70_000)
    assert config.margin_available == 0
    opening = SimState.initial(config)
    assert opening.mortgage_balance == pytest.approx(170_000)
    assert opening.heloc_balance == 350_000


@pytest.mark.parametrize("readvances", [False, True])
def test_a_loan_that_fills_the_charge_stays_under_it_every_year(readvances):
    plan = _refinance(70_000)
    plan.use_readvanceable = readvances
    result = simulate.evaluate_overlay(_household(), plan)
    assert result["year_by_year"]
    for year in result["year_by_year"]:
        assert year["mortgage_balance"] + year["heloc_balance"] <= 520_000.01


@both_overlays
def test_a_line_with_nothing_drawn_leaves_the_whole_charge(refinance):
    undrawn = _household(line=(400_000, 0))
    assert refinance(undrawn, 420_000).mortgage_balance == pytest.approx(520_000)
    with pytest.raises(ChargeLimitExceededError):
        refinance(undrawn, 420_100)


@both_overlays
def test_a_secured_line_of_credit_counts_against_the_charge(refinance):
    """Loading counts its limit, so a refinance has to as well. Without the home
    behind it, the same line of credit takes nothing from the charge."""
    lines = {"line": (50_000, 0), "credit": 300_000}
    assert refinance(_household(**lines), 120_000).mortgage_balance == pytest.approx(220_000)
    with pytest.raises(ChargeLimitExceededError, match=r"\$300,000"):
        refinance(_household(**lines), 125_000)
    unsecured = _household(line=(50_000, 0))
    unsecured["property"]["credit_facility_limit"] = 300_000
    assert refinance(unsecured, 125_000).mortgage_balance == pytest.approx(225_000)


def test_a_household_without_a_home_is_told_so():
    """The message used to divide by the value of the home."""
    cfg = copy.deepcopy(_household(line=(50_000, 0)))
    cfg["property"].update(house_value=0, mortgage_balance=0, margin_available=0)
    with pytest.raises(ChargeLimitExceededError, match="no home"):
        apply_overlay(cfg, ScenarioOverlay(label="Refinance", cash_out=50_000,
                                           refinance_amortization_years=25))


def test_optimize_says_that_a_declared_refinance_needs_a_home(tmp_path, monkeypatch, capsys):
    """A renter's document can declare a cash-out and a mortgage structure
    (#659). The plans that borrow nothing are still ranked."""
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    doc["properties"], doc["liabilities"] = [], []
    doc["decisions"]["horizon"]["until_age"] = 48
    doc["decisions"]["mortgage"].update(
        renewal_options=[],
        structure_options=[{"id": "whole", "label": "All in one loan", "revolving_share": 0.0}],
        refinance_options=[{"id": "borrow", "label": "Borrow", "cash_out": 50_000,
                            "amortization_years": 20}])
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["optimize.py", "--input", str(source)])
    optimize.main()
    printed = capsys.readouterr().out
    assert "there is no home to secure it" in printed
    assert "RANKED STRATEGIES" in printed


@pytest.fixture
def compare(tmp_path, monkeypatch, capsys):
    """Run ``compare-scenarios`` without ``--optimize``. It returns what was
    printed and the JSON report, and writes only under ``tmp_path``."""
    def run(**options):
        source, report = tmp_path / "input.json", tmp_path / "report.json"
        source.write_text(json.dumps(_document(**options)))
        monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
        # A winner that borrows to invest starts 1,500 simulations of its own.
        monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
        monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                          "--json", str(report), "--top-n", "400"])
        simulate.main()
        return capsys.readouterr().out, json.loads(report.read_text())
    return run


def test_a_declared_refinance_over_the_charge_is_listed_and_the_rest_ranked(compare):
    printed, report = compare(refinances=[0, 90_000])
    assert report["results"] and all(r["cash_out"] == 0 for r in report["results"])
    assert len(report["refused"]) == len(report["results"])
    for plan in report["refused"]:
        assert "Borrow 90000" in plan["label"]
        assert "$540,000 of secured debt" in plan["reason"]
    assert report["refused"][0]["label"] in printed
    assert printed.count(report["refused"][0]["reason"]) == 1
    hidden = len(report["refused"]) - printed.count("Refused, not ranked: ")
    assert hidden > 0 and f"... and {hidden} more plans, for the same reason" in printed


def test_the_default_grid_refuses_the_one_loan_a_small_balance_rules_out(compare):
    """Declaring no refinance tries every 5% step up to 80%. With $5,000 drawn,
    the last step is $5,000 over the charge."""
    printed, report = compare(mortgage=340_000, line=(150_000, 5_000))
    ranked = {round(r["ltv"], 2) for r in report["results"]}
    assert max(ranked) == 0.75
    assert {round(r["ltv"], 2) for r in report["refused"]} == {0.80}
    assert all("$525,000 of secured debt" in r["reason"] for r in report["refused"])
    assert "Refused, not ranked" in printed


def test_a_comparison_with_nothing_to_rank_says_why(compare, capsys):
    with pytest.raises(SystemExit, match="refused every plan"):
        compare(refinances=[90_000])
    assert "$540,000 of secured debt" in capsys.readouterr().out


def test_an_error_that_is_not_a_refusal_stops_the_comparison(compare, monkeypatch):
    def broken(*args, **kwargs):
        raise InvariantBreachedError("cash_is_conserved", [Violation(2026, "injected", 1.0)], 3)
    monkeypatch.setattr(simulate, "evaluate_overlay", broken)
    with pytest.raises(InvariantBreachedError, match="cash_is_conserved"):
        compare(refinances=[0])


@both_overlays
@pytest.mark.parametrize("options, most", [
    pytest.param({"line": (400_000, 0)}, 420_000, id="nothing drawn"),
    pytest.param({}, 70_000, id="a line partly drawn"),
    pytest.param({"line": (420_000, 20_000)}, 400_000, id="more room than the loan"),
    pytest.param({"line": (420_000, 420_000)}, 0, id="no room left"),
    pytest.param({"line": (50_000, 0), "credit": 300_000}, 120_000, id="a secured line of credit"),
])
def test_the_largest_refinance_is_the_last_one_accepted(refinance, options, most):
    cfg = _household(**options)
    assert max_refinance_ltv(cfg) * _HOME - _MORTGAGE == pytest.approx(most)
    refinance(cfg, most)
    with pytest.raises(ChargeLimitExceededError):
        refinance(cfg, most + 100)


def test_the_largest_refinance_stays_under_the_households_own_maximum():
    cfg = _household()
    cfg["property"]["ltv_max"] = 0.20
    assert max_refinance_ltv(cfg) == 0.20


def test_rounding_is_not_another_debt():
    """0.80 of this home, divided by the home again, lands just under 0.80."""
    cfg = _household(line=(50_000, 0))
    cfg["property"]["house_value"] = 390_001
    assert max_refinance_ltv(cfg) == 0.80


def test_rounding_is_not_a_refinance():
    """Its debts fill the charge, so the largest refinance borrows nothing. The
    ratio multiplied back gives a tiny fraction of a cent, which used to spread
    the whole mortgage over the term of a new loan."""
    cfg = _household()
    cfg["property"].update(house_value=480_000, mortgage_balance=250_000,
                           margin_available=0, heloc_opening_balance=134_000)
    most = max_refinance_ltv(cfg)
    assert optimize._cashout_for_ltv(cfg, most) == 0
    before = SimulationConfig.from_dict(cfg)
    assert apply_ltv_overlay(before, most, refinance_amortization_years=25) == before


@pytest.fixture
def loans(monkeypatch):
    """What each plan borrows, recorded in place of simulating it."""
    borrowed = []

    def optimization(*args, overlay, **kwargs):
        borrowed.append(overlay.cash_out)
        return [{"net_benefit": 1.0, "strategy": "s"}]

    def strategy(*args, lump_sum, **kwargs):
        borrowed.append(lump_sum)
        return {"objective_score": 1.0}

    monkeypatch.setattr(optimize, "run_optimization", optimization)
    monkeypatch.setattr(optimize, "evaluate_strategy_with_simulation", strategy)
    return borrowed


@pytest.mark.parametrize("analysis", [
    pytest.param(lambda cfg: optimize.simulated_deduct_timing(cfg), id="deduction timing"),
    pytest.param(lambda cfg: optimize.run_rate_comparison(
        cfg, "input.json", optimize.discover_rate_anchors(cfg)), id="rate comparison"),
    pytest.param(lambda cfg: optimize.run_runway_sweep(cfg, [date(2027, 1, 1)]),
                 id="runway"),
])
def test_every_analysis_at_the_maximum_borrows_what_is_left(loans, analysis):
    analysis(_household())
    assert loans and all(loan == pytest.approx(70_000) for loan in loans)


def test_the_cash_out_planner_agrees_with_the_headline(capsys):
    cfg = _household(mortgage=340_000, line=(150_000, 5_000))
    plan = optimize.compute_min_extraction(
        cfg, investment_return=0.05, max_ltv=max_refinance_ltv(cfg))
    assert plan.excess_cashout > 0, "this household no longer prints the excess"
    optimize.print_cashout_report(plan)
    printed = capsys.readouterr().out
    assert "EXCESS CASH-OUT AT 79.2% LTV" in printed
    assert re.search(r"79\.2% LTV cash-out: +\$ +175,000", printed)


def test_an_error_on_a_plan_that_borrows_nothing_is_not_a_refused_loan(compare, monkeypatch):
    def broken(*args, **kwargs):
        raise InvariantBreachedError("total_secured_debt_within_charge_limit",
                                     [Violation(2026, "injected", 1.0)], 3)
    monkeypatch.setattr(simulate, "evaluate_overlay", broken)
    with pytest.raises(InvariantBreachedError):
        compare(refinances=[0])


def test_nothing_can_be_borrowed_without_a_home():
    cfg = _household()
    cfg["property"]["house_value"] = 0
    assert max_refinance_ltv(cfg) == 0


def test_optimize_refinances_to_what_the_charge_has_left(tmp_path, monkeypatch, capsys):
    """Its headline takes every plan to the maximum. With $5,000 drawn, 80% is
    $5,000 too much, and the command has to finish at the loan that fits."""
    source = tmp_path / "input.json"
    source.write_text(json.dumps(_document(mortgage=340_000, line=(150_000, 5_000))))
    ranked = []
    explore = optimize.explore

    def record(name, *args, **kwargs):
        found = explore(name, *args, **kwargs)
        if name == "income_scenario":
            ranked.extend(found)
        return found

    monkeypatch.setattr(optimize, "explore", record)
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["optimize.py", "--input", str(source)])
    optimize.main()
    printed = capsys.readouterr().out
    assert ranked
    for plan in ranked:
        assert 340_000 + plan["cash_out"] + 5_000 == pytest.approx(520_000)
    assert "refinanced to MAX LTV 79.2% (cash-out $175,000)" in printed
    assert "lower the maximum from 80% (cash-out $180,000)" in printed
    assert re.search(r"79\.2% LTV cash-out: +\$ +175,000", printed), "the planner disagrees"
