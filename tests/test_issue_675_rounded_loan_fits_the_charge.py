"""The default list of refinances rounds each loan to the nearest $1,000. It must
never round one past what the household may borrow (#675).

The household owes $340,000 on its mortgage and nothing on its $150,000
home-equity line. The home secures 80% of its value. All figures are made up.
"""
import json
import os
import sys

import pytest

import input_contract
import output_paths
import simulate
from scenario_discovery import discover_anchors
from scenario_overlay import apply_overlay, refinances_to_compare

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")


def _document(home, *, drawn=0, secured=False, refinances=()):
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    doc["properties"][0]["value"]["amount"] = home
    line = next(x for x in doc["liabilities"] if x["kind"] == "heloc")
    line["balance"]["amount"] = drawn
    if secured:  # the example's $30,000 line of credit, on the home
        credit = next(x for x in doc["liabilities"] if x["kind"] == "line_of_credit")
        credit["collateral"] = doc["properties"][0]["id"]
    choices = doc["decisions"]["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = [
        {"id": f"cash_{amount}", "label": f"Borrow {amount}", "cash_out": amount,
         "amortization_years": 25} for amount in refinances]
    doc["decisions"]["horizon"]["until_age"] = 48
    return doc


def _plans(builder, home, **options):
    """Every plan the builder makes for this home, with its configuration."""
    cfg = input_contract.to_internal_config(_document(home, **options))
    anchors = discover_anchors(cfg)
    if builder == "build_all_overlays":
        plans = [c["overlay"] for c in simulate.build_all_overlays(cfg, anchors)]
    else:
        plans = simulate.enumerate_overlays(cfg, anchors=anchors)
    return cfg, plans


def _loan_to_80(plans):
    (loan,) = {p.cash_out for p in plans if "Refinance to 80% LTV" in p.label}
    return loan


both_builders = pytest.mark.parametrize(
    "builder", ["build_all_overlays", "enumerate_overlays"])


def test_a_home_that_rounds_past_the_charge_gets_its_comparison(tmp_path, monkeypatch, capsys):
    """80% of $651,000 is $520,800, and the mortgage was rounded to $521,000."""
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(_document(651_000)))
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                      "--json", str(report), "--top-n", "4000"])
    simulate.main()
    capsys.readouterr()
    ranked = json.loads(report.read_text())
    assert ranked["refused"] == []
    assert max(r["cash_out"] for r in ranked["results"]) == 180_000


@both_builders
@pytest.mark.parametrize("home, loan", [
    pytest.param(651_250, 181_000, id="exactly at the limit"),
    pytest.param(651_249, 180_000, id="80 cents under it"),
    pytest.param(616_000, 152_000, id="616,000"),
    pytest.param(652_000, 181_000, id="652,000"),
    pytest.param(1_001_000, 460_000, id="1,001,000"),
    pytest.param(2_997_000, 2_057_000, id="2,997,000"),
])
def test_the_loan_to_80_is_the_last_thousand_that_fits(builder, home, loan):
    cfg, plans = _plans(builder, home)
    assert _loan_to_80(plans) == loan
    for plan in plans:
        apply_overlay(cfg, plan)  # raises when the charge can't secure the plan


@both_builders
@pytest.mark.parametrize("home", [650_000, 653_000, 654_000, 655_000, 1_003_000])
def test_a_loan_that_already_fits_is_unchanged(builder, home):
    """Rounded up or down, whatever fits the charge keeps today's amount."""
    cfg, plans = _plans(builder, home)
    listed = discover_anchors(cfg)["refinance"]
    assert {p.cash_out for p in plans} == {r["cash_out"] for r in listed}
    assert refinances_to_compare(cfg, listed) == listed


@both_builders
def test_less_than_a_thousand_left_is_not_a_refinance(builder):
    """$560 can be borrowed. It was rounded to $1,000, over the limit."""
    cfg = input_contract.to_internal_config(_document(650_000))
    cfg["property"].update(house_value=425_700, margin_available=100)
    anchors = discover_anchors(cfg)
    assert anchors["refinance"][-1]["cash_out"] == 1_000
    plans = ([c["overlay"] for c in simulate.build_all_overlays(cfg, anchors)]
             if builder == "build_all_overlays"
             else simulate.enumerate_overlays(cfg, anchors=anchors))
    assert {p.cash_out for p in plans} == {0}


def test_a_household_without_a_home_has_nothing_to_fit():
    """Its property has no value and no mortgage to read."""
    renewal = [{"id": "no_refinance", "label": "Renew", "cash_out": 0, "ltv": 0}]
    for refinances in ([], renewal):
        assert refinances_to_compare({"property": {}}, refinances) == refinances


def test_a_household_without_a_mortgage_can_round_down_too():
    """80% of $501,000 is $400,800."""
    loan = {"id": "refi_80", "label": "Refinance to 80% LTV", "ltv": 0.80, "cash_out": 401_000}
    assert refinances_to_compare({"property": {"house_value": 501_000}}, [loan]) == [
        {**loan, "cash_out": 400_000}]


@both_builders
@pytest.mark.parametrize("other_debt", [{"drawn": 5_000}, {"secured": True}])
def test_a_loan_that_other_debts_rule_out_is_not_trimmed(builder, other_debt):
    """80% itself is then too much. The comparison lists that plan as refused
    (#657) instead of changing its amount."""
    _, plans = _plans(builder, 651_000, **other_debt)
    assert _loan_to_80(plans) == 181_000


@both_builders
def test_a_declared_amount_is_never_rounded(builder):
    _, plans = _plans(builder, 651_000, refinances=[180_900])
    assert {p.cash_out for p in plans} == {180_900}
