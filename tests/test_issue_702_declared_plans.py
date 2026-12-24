"""``compare-scenarios`` ranks the savings plans a household declares (issue #702).

Each test starts from an input document. The old ones filled the loaded config by
hand, under a key the loader never fills, so they passed while the plans written in
``decisions.contribution_strategy`` were ignored.
"""
import contextlib
import csv
import html
import io
import json
import logging
import sys
from types import SimpleNamespace

import pytest

import input_contract
import output_paths
import simulate
import simulation
from contract_errors import ContractAdaptationError
from countries.canada.strategies import STRATEGY_BALANCED
from objective import MAX_NET_BENEFIT
from ranking import rank_results
from scenario_overlay import ScenarioOverlay
from test_compare_scenarios_ranking import _doc

_SHARES = ("rrsp_pct", "spousal_rrsp_pct", "tfsa_pct", "fhsa_pct", "resp_pct", "non_reg_pct")
_BUILT_IN = tuple(getattr(STRATEGY_BALANCED, name) for name in _SHARES)
_OWN = (0.5, 0.1, 0.2, 0.0, 0.1, 0.1)


def _declared(plan_id, label, shares, *, smith=False, later=False):
    return {"id": plan_id, "label": label, "allocation": dict(zip(_SHARES, shares)),
            "use_smith": smith, "deduct_later": later,
            "deduct_later_bracket_target": None}


@pytest.fixture
def compare(tmp_path, monkeypatch):
    """Run the command on a document that declares these plans."""
    def run(*plans, change=None, top_n=500, refused=False, **options):
        doc = _doc(until_age=50, **options)
        if change is not None:
            change(doc)
        doc["decisions"]["contribution_strategy"] = list(plans)
        source = tmp_path / "input.json"
        source.write_text(json.dumps(doc))
        evaluated, real = [], simulate.evaluate_overlay

        def spy(*args, **kwargs):
            evaluated.append(real(*args, **kwargs))
            return evaluated[-1]

        monkeypatch.setattr(simulate, "evaluate_overlay", spy)
        monkeypatch.setattr(simulate, "run_monte_carlo", lambda *args, **kwargs: [])
        monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
        monkeypatch.setattr(sys, "argv", [
            "compare-scenarios", "--input", str(source), "--top-n", str(top_n),
            "--json", str(tmp_path / "r.json"), "--csv", str(tmp_path / "r.csv"),
            "--html", str(tmp_path / "r.html")])
        printed = io.StringIO()
        logging.disable(logging.WARNING)
        try:
            with contextlib.redirect_stdout(printed), (
                    pytest.raises(SystemExit, match="refused every plan") if refused
                    else contextlib.nullcontext()):
                simulate.main()
        finally:
            logging.disable(logging.NOTSET)
        if refused:  # the command stops there, and exports nothing
            return SimpleNamespace(printed=printed.getvalue())
        plans_run = [(row["label"], tuple(row["candidate"].strategy_alloc[name] for name in _SHARES))
                     for row in evaluated]
        return SimpleNamespace(
            plans=plans_run, evaluated=evaluated, shares={shares for _, shares in plans_run},
            printed=printed.getvalue(),
            csv=list(csv.DictReader(io.StringIO((tmp_path / "r.csv").read_text()))),
            html=html.unescape((tmp_path / "r.html").read_text()),
            json=(exported := json.loads((tmp_path / "r.json").read_text())),
            rows=exported["results"])
    return run


def test_a_declared_plan_is_ranked_beside_the_built_in_ones(compare):
    run = compare(_declared("mine", "My own plan", _OWN))
    assert _OWN in run.shares
    assert _BUILT_IN in run.shares


def test_two_plans_with_one_id_have_two_names(compare):
    """The declared "balanced" and the built-in one are different plans."""
    run = compare(_declared("balanced", "Balanced", _OWN))
    ranked_as_balanced = {shares for (_, shares), row in zip(run.plans, run.evaluated)
                          if row["strategy_id"] == "balanced"}
    assert ranked_as_balanced == {_OWN, _BUILT_IN}
    labels = {shares: {label for label, own in run.plans if own == shares}
              for shares in (_OWN, _BUILT_IN)}
    assert labels[_OWN] and labels[_BUILT_IN]
    assert not labels[_OWN] & labels[_BUILT_IN]


def test_a_declared_plan_equal_to_a_built_in_one_marks_its_own_row(compare):
    """Same shares, so no new row. The grid also tries them with the other
    deduction timing, which isn't the plan the household declared."""
    without = compare()
    run = compare(_declared("mine", "My own plan", _BUILT_IN, later=True))
    assert len(run.rows) == len(without.rows)
    marked = [row for row in run.rows if row.get("strategy_declared")]
    assert marked
    assert all(row["deduct_later"] and not row["use_readvanceable"] for row in marked)
    same_shares = [row for row in run.rows if row["strategy_id"] == marked[0]["strategy_id"]]
    assert len(same_shares) > len(marked)
    assert {row["strategy_origin"] for row in marked} == {"built-in"}
    said = [line for line in run.printed.splitlines()
            if "your shares, with other options than you declared" in line]
    assert len(said) == len(same_shares) - len(marked)


def test_a_smith_plan_without_a_line_is_listed_as_not_possible(compare):
    run = compare(_declared("levered", "Borrow to invest", _OWN, smith=True))
    assert any("Borrow to invest" in line and "not possible" in line
               for line in run.printed.splitlines())
    assert not any(row.get("strategy_declared") for row in run.rows)
    _left_out_everywhere(run, "Borrow to invest", "not possible")


def _left_out_everywhere(run, label, reason):
    """The plan isn't ranked under any options, and every output says why."""
    assert _OWN not in run.shares
    listed, = run.json["metadata"]["strategy_not_possible"]
    assert listed["label"] == label and listed["reason"].startswith(reason)
    assert [row["refused"] for row in run.csv if row["label"] == label] == [listed["reason"]]
    assert any(label in line and listed["reason"] in line
               for line in run.printed.splitlines())
    assert label in run.html and listed["reason"] in run.html


def test_a_smith_plan_that_costs_more_than_it_earns_says_so(compare):
    """The household has the line, so "not possible" would be wrong."""
    run = compare(_declared("levered", "Borrow to invest", _OWN, smith=True),
                  heloc=True, returns='{"type": "fixed", "rate": 0.01}')
    _left_out_everywhere(run, "Borrow to invest", "not ranked: borrowing")


def test_a_smith_plan_marks_only_the_rows_that_borrow(compare):
    run = compare(_declared("levered", "Borrow to invest", _OWN, smith=True), heloc=True)
    mine = [row for row in run.evaluated if row["strategy_id"] == "levered"]
    assert {(row["use_readvanceable"], row["deduct_later"], row["strategy_declared"])
            for row in mine} == {(True, False, True), (True, True, False),
                                 (False, False, False), (False, True, False)}


def test_a_declared_timing_is_ranked_even_where_discovery_would_skip_it(compare):
    """Equal incomes and little RRSP room: nothing suggests spacing the deductions."""
    def equal_incomes(doc):
        for person in doc["people"]:
            person["incomes"][0]["amount"] = 96_000
            person["room"]["rrsp"]["contribution_room"] = 1_000

    without = compare(change=equal_incomes)
    assert not any(row["deduct_later"] for row in without.rows)
    run = compare(_declared("mine", "My own plan", _OWN, later=True), change=equal_incomes)
    marked = [row for row in run.rows if row["strategy_declared"]]
    assert marked and all(row["deduct_later"] for row in marked)


def test_two_declared_plans_with_the_same_shares_each_keep_their_name(compare):
    """They are one entry in the grid, and differ only by their options."""
    run = compare(_declared("steady", "Steady", _OWN),
                  _declared("staggered", "Staggered", _OWN, later=True))
    marked = {(row["deduct_later"], row["strategy_note"])
              for row in run.rows if row["strategy_declared"]}
    assert marked == {(False, 'your plan: "Steady"'), (True, 'your plan: "Staggered"')}
    assert {row["strategy_note"] for row in run.csv} >= {note for _, note in marked}


def test_two_declared_plans_with_one_name_are_told_apart(compare):
    run = compare(_declared("first", "Mine", _OWN),
                  _declared("second", "Mine", (0.2, 0.1, 0.5, 0.0, 0.1, 0.1)))
    assert "Mine (declared, first)" in run.printed + run.html
    assert "Mine (declared, second)" in run.printed + run.html


def test_each_declared_plan_has_its_line_whatever_the_table_shows(compare):
    run = compare(_declared("mine", "My own plan", _OWN), top_n=1)
    line, = (line for line in run.printed.splitlines()
             if line.startswith('     "My own plan" (mine): '))
    ranks = [rank for rank, row in enumerate(run.rows, 1) if row["strategy_declared"]]
    assert f"rank {ranks[0]} of {len(run.rows)}," in line
    assert run.rows[ranks[0] - 1]["label"] in line


def test_a_declared_plan_refused_at_every_loan_says_so(compare):
    def only_a_loan_above_the_charge(doc):
        option, = doc["decisions"]["mortgage"]["refinance_options"]
        option["cash_out"] = 600_000

    run = compare(_declared("steady", "Steady", _OWN),
                  _declared("staggered", "Staggered", _OWN, later=True),
                  change=only_a_loan_above_the_charge, refused=True)
    for plan in ('"Steady" (steady)', '"Staggered" (staggered)'):
        assert f"{plan}: not ranked: the engine refused every loan" in run.printed
    # They share a label, and the refused list still names each of them.
    for name in ("Steady", "Staggered"):
        assert any("Refused, not ranked" in line and f'(your plan: "{name}")' in line
                   for line in run.printed.splitlines())


def test_a_declared_plan_is_not_called_refused_when_nothing_was_tried(compare):
    """No line of credit and no refinance to try: the engine refused nothing."""
    run = compare(_declared("mine", "My own plan", _OWN), refinance=False)
    assert not run.rows and not run.json["refused"]
    assert '"My own plan" (mine): not ranked: there was no scenario' in run.printed


def test_two_declared_plans_with_one_id_are_refused():
    """The loader kept the last one and said nothing."""
    doc = _doc()
    doc["decisions"]["contribution_strategy"] = [
        _declared("mine", "First", _OWN), _declared("mine", "Second", _BUILT_IN)]
    with pytest.raises(ContractAdaptationError, match="mine.*First.*Second"):
        input_contract.to_internal_config(doc)


def test_an_fhsa_variant_of_a_declared_plan_is_not_the_declared_plan(tmp_path):
    """Discovery moves part of a plan into the FHSA. Nobody declared that split.

    The date is set on the loaded config because no document can state it: the
    loader doesn't map ``accounts[].fhsa.first_time_buyer_since``.
    """
    doc = _doc()
    doc["decisions"]["contribution_strategy"] = [_declared("mine", "My own plan", _OWN)]
    source = tmp_path / "input.json"
    source.write_text(json.dumps(doc))
    cfg = input_contract.load_and_map(str(source))
    cfg["family"]["members"][0].update(
        fhsa_first_time_buyer_since="2023-05-01",
        fhsa_room_accumulated=8_000, fhsa_lifetime_limit=40_000)
    plans = simulate.discover_anchors(cfg)["strategy"]
    assert any(plan["fhsa_pct"] > 0 for plan in plans)
    mine = [plan for plan in plans if plan["rrsp_pct"] == _OWN[0]]
    assert {(plan["fhsa_pct"] > 0, plan["origin"], bool(plan["declarations"]))
            for plan in mine} == {(False, "declared", True), (True, "variant", False)}


def test_the_report_shows_the_winners_own_shares(tmp_path, monkeypatch):
    """The report looked the plan up among the built-in ones, and showed
    "balanced" for any other."""
    source = tmp_path / "input.json"
    source.write_text(json.dumps(_doc(until_age=50)))
    cfg = input_contract.load_and_map(str(source))
    plan = {"id": "mine", "label": "My own plan", **dict(zip(_SHARES, _OWN)),
            "child_tfsa_pct": 0.0, "child_fhsa_pct": 0.0, "child_rrsp_pct": 0.0,
            "child_non_reg_pct": 0.0, "prioritize_readvanceable": False,
            "deduct_later": False}
    row = simulate.evaluate_overlay(
        cfg, ScenarioOverlay(label="My own plan", mortgage_rate=0.05), strategy_alloc=plan)
    shown, real = [], simulation.FamilySimulation.run

    def spy(self):
        shown.append(tuple(getattr(self.strategy, name) for name in _SHARES))
        return real(self)

    monkeypatch.setattr(simulation.FamilySimulation, "run", spy)
    page = tmp_path / "r.html"
    simulate.export_html(rank_results([row], MAX_NET_BENEFIT), cfg, str(page))
    assert shown and all(shares == _OWN for shares in shown)
    scenario, = (line for line in page.read_text().splitlines()
                 if "<strong>Scenario:</strong>" in line)
    assert "My own plan" in html.unescape(scenario)

    del plan["label"]
    with pytest.raises(KeyError, match="label"):  # never another plan's name and shares
        simulate.export_html(rank_results([row], MAX_NET_BENEFIT), cfg, str(page))
