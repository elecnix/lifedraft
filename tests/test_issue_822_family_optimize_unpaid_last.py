"""Issue #822: ``family-optimize`` puts a plan that leaves bills unpaid below the
ones that pay, on an invented couple of issue #819 that owes a loan payment.

They save 8,000 in a TFSA or in an FHSA. The yearly check doesn't sell an FHSA, so
the FHSA plan has the best score and is called unable to pay. That shows the order,
not a couple that really can't pay. Issue #720 makes the check sell the FHSA.
"""
import contextlib
import io
import json
import re
import sys

import optimize
from _issue_819_household import couple_saving_in_a_tfsa_or_an_fhsa


def _run(tmp_path, monkeypatch):
    """The plans of the real command, and what it prints from its ranked list on."""
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(couple_saving_in_a_tfsa_or_an_fhsa()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "family-optimize", "--input", str(source), "--json", str(report)])
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        optimize.main()
    return (json.loads(report.read_text(encoding="utf-8"))["scenarios"],
            printed.getvalue().split("RANKED STRATEGIES", 1)[1])


def _names(table):
    return re.findall(r"^  \d+ +(\S+)", table, flags=re.MULTILINE)


def test_a_plan_with_unpaid_bills_and_the_best_score_is_printed_last(tmp_path, monkeypatch):
    plans, printed = _run(tmp_path, monkeypatch)
    best = max(plans, key=lambda plan: plan["objective_score"])
    assert best["strategy"] == "fhsa"
    assert (best["ruined"], best["exhausted"]) == (True, False)
    assert best["solvency"]["uncovered_shortfall"] >= 0.01
    paying = sorted((p for p in plans if not p["ruined"]), key=lambda p: -p["objective_score"])
    assert [p["strategy"] for p in paying] == ["tfsa", "no_readvance"]

    names = _names(printed.split("AFTER-TAX ESTATE", 1)[0])
    assert names == ["tfsa", "no_readvance", "fhsa"]


def test_the_estate_table_puts_it_last_too(tmp_path, monkeypatch):
    """The FHSA plan leaves the most to the heirs, and that doesn't pay its bills."""
    plans, printed = _run(tmp_path, monkeypatch)
    by_estate = sorted(plans, key=lambda plan: -plan["after_tax_estate"])
    assert [p["strategy"] for p in by_estate] == ["fhsa", "tfsa", "no_readvance"]

    table = printed.split("AFTER-TAX ESTATE", 1)[1]
    assert _names(table) == ["tfsa", "no_readvance", "fhsa"]
    assert ("A plan that runs short or leaves bills unpaid comes after the others, "
            "whatever it leaves.") in table


def test_unpaid_bills_are_not_printed_as_a_disagreement_between_objectives(
        tmp_path, monkeypatch):
    """Both objectives give the FHSA plan the best score, so they agree. A real
    disagreement stays printed: see test_issue_290_net_benefit_registered_tax.py."""
    plans, printed = _run(tmp_path, monkeypatch)
    for figure in ("net_benefit", "after_tax_estate"):
        assert max(plans, key=lambda plan: plan[figure])["strategy"] == "fhsa"
    assert "THE TWO OBJECTIVES DISAGREE" not in printed
