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


def test_a_plan_with_unpaid_bills_and_the_best_score_is_printed_last(tmp_path, monkeypatch):
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(couple_saving_in_a_tfsa_or_an_fhsa()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "family-optimize", "--input", str(source), "--json", str(report)])
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        optimize.main()

    plans = json.loads(report.read_text(encoding="utf-8"))["scenarios"]
    best = max(plans, key=lambda plan: plan["objective_score"])
    assert best["strategy"] == "fhsa"
    assert (best["ruined"], best["exhausted"]) == (True, False)
    assert best["solvency"]["uncovered_shortfall"] >= 0.01
    paying = sorted((p for p in plans if not p["ruined"]), key=lambda p: -p["objective_score"])
    assert [p["strategy"] for p in paying] == ["tfsa", "no_readvance"]

    ranked = printed.getvalue().split("RANKED STRATEGIES", 1)[1].split("AFTER-TAX ESTATE", 1)[0]
    names = re.findall(r"^  \d+ +(\S+)", ranked, flags=re.MULTILINE)
    assert names == ["tfsa", "no_readvance", "fhsa"]
