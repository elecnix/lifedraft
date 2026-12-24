"""``optimize.py`` puts first the plan that leaves the least spending unpaid when
every plan runs out of money (#685).

The household is the second document of ``docs/TUTORIAL.md``. All its plans run
out, and at least two of them end with the same score.
"""
import json
import re
import sys
from pathlib import Path

import pytest

import optimize
import output_paths
from decumulation import ranking_key

TUTORIAL = Path(__file__).resolve().parent.parent / "docs" / "TUTORIAL.md"


def test_the_plan_that_pays_for_more_ranks_first(tmp_path, monkeypatch, capsys):
    documents = [json.loads(block) for block in re.findall(
        r"^```json\n(.*?)^```", TUTORIAL.read_text(encoding="utf-8"), re.S | re.M)]
    second = [d for d in documents if isinstance(d, dict)][1]
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    page, text, notes = (tmp_path / name for name in ("r.html", "r.txt", "r.md"))
    source.write_text(json.dumps(second), encoding="utf-8")
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["optimize.py", "--input", str(source),
                                      "--json", str(report), "--html", str(page),
                                      "--txt", str(text), "--md", str(notes)])
    optimize.main()
    printed = capsys.readouterr().out
    plans = json.loads(report.read_text(encoding="utf-8"))["scenarios"]
    unmet = {p["strategy"]: p["drawdown_shortfall"]["total_unmet"] for p in plans}
    assert len(unmet) == len(plans), "two plans share a name, so the table can't tell them apart"
    scores = [round(p["objective_score"], 2) for p in plans]
    assert all(p["exhausted"] for p in plans), "this household no longer runs out"
    assert len(set(unmet.values())) > 1 and len(set(scores)) < len(scores), (
        "this household no longer has a tie that unmet spending breaks")

    table = printed.split("RANKED STRATEGIES", 1)[1]
    ranked = re.findall(r"^  \d+ +(\S.*?)(?: 📋)? +\$ *-?\d+k$", table, re.M)[:len(plans)]
    assert [unmet[name] for name in ranked] == sorted(unmet.values()), (
        "a plan that leaves more unpaid ranks above another")
    assert [p["strategy"] for p in plans] == ranked

    note = "Every plan here runs out; they are ordered by unpaid retirement spending, least first."
    assert json.loads(report.read_text(encoding="utf-8"))["ranking_basis"] == [note]
    for report_file in (page, text, notes):
        assert report_file.read_text(encoding="utf-8").count(note) == 1
    # The command prints a second ranking of the same plans, by estate.
    assert printed.count(note) == 2


@pytest.mark.parametrize("summary", [None, {}, {"total_unmet": None}])
def test_a_plan_that_runs_out_must_say_by_how_much(summary):
    """The callers that sort without ``rank_results`` stop too."""
    row = {"label": "silent", "exhausted": True, "drawdown_shortfall": summary}
    with pytest.raises(ValueError, match="'silent'.*total_unmet"):
        ranking_key(row, 1.0)


def _plan(name, estate, *, unmet):
    return {"strategy": name, "deduct_later": False, "net_benefit": 1.0,
            "after_tax_estate": estate, "exhausted": unmet > 0,
            "drawdown_shortfall": {"exhausted": unmet > 0, "total_unmet": unmet}}


def test_the_estate_ranking_follows_the_same_rule(capsys):
    plans = [_plan("out_large_estate", 900_000.0, unmet=50_000.0),
             _plan("out_pays_more", 100_000.0, unmet=20_000.0),
             _plan("funded_small_estate", 5_000.0, unmet=0.0),
             _plan("funded_large_estate", 50_000.0, unmet=0.0)]
    optimize._print_estate_ranking(plans[3:], plans)
    printed = capsys.readouterr().out
    assert re.findall(r"^  \d+ +(\w+)", printed, re.M) == [
        "funded_large_estate", "funded_small_estate", "out_pays_more", "out_large_estate"]
    assert "2 of these plans run out; they rank last" in printed
