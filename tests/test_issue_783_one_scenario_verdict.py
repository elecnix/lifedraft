"""Issue #783: with one income scenario, optimize's console still says whether the plan
pays its bills. Each test runs the real command on a household document."""
import json
import sys
from pathlib import Path

import pytest

import optimize
from test_issue_625_dated_cash_in_solvency import _flow

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples/lifedraft/minimal-two-adult/input.json")
JOB_LOSS = {"income_id": "p1_employment", "kind": "ei", "amount": 30_000,
            "from": "2027-01-01", "to": "2027-12-31"}


@pytest.fixture
def console(tmp_path, monkeypatch, capsys):
    """``run(budget, overrides)`` -> what ``optimize`` prints for a household with one
    income scenario and one plan."""
    def run(budget, overrides=(), bill=None, every_plan=False, options=()):
        doc = json.loads(EXAMPLE.read_text())
        decisions = doc["decisions"]
        decisions["income"] = [{"id": "only", "label": "The only scenario",
                                "overrides": list(overrides)}]
        if not every_plan:
            decisions["contribution_strategy"] = decisions["contribution_strategy"][:1]
        decisions["mortgage"]["refinance_options"] = decisions["mortgage"]["refinance_options"][:1]
        for entry in decisions["retirement_age"]:
            entry["candidate_ages"] = entry["candidate_ages"][-1:]
        if budget is None:
            del doc["household_budget"]
        else:
            doc["household_budget"]["annual_living_costs"] = budget
        if bill is not None:
            doc["cash_flows"] = [_flow(-bill, 2028)]
        path = tmp_path / "input.json"
        path.write_text(json.dumps(doc))
        files = {kind: tmp_path / f"report.{kind}" for kind in ("txt", "html", "md")}
        monkeypatch.setattr(sys, "argv", [
            "optimize.py", "--input", str(path), *options,
            *(arg for kind, file in files.items() for arg in (f"--{kind}", str(file)))])
        capsys.readouterr()
        optimize.main()
        run.files = {kind: file.read_text() for kind, file in files.items()}
        return capsys.readouterr().out
    return run


def _ruin(text):
    """The "Ruin" cell of the only scenario in the solvency section."""
    section = text.split("SOLVENCY BY INCOME SCENARIO", 1)[1]
    row = next(line for line in section.splitlines() if "The only scenario" in line)
    return row.split("$")[0].split()[-1]  # the money columns follow it


def _said_everywhere(console, text, sentence):
    for name, report in {"console": text, **console.files}.items():
        assert sentence in " ".join(report.split()), name


def test_unpaid_bills_are_said_with_what_was_sold(console):
    text = console(230_000)
    assert _ruin(text) == "6"
    assert "'The only scenario' -- what the household was FORCED TO SELL" in text
    assert "is an estimate: $" in text  # a note that belongs beside the verdict (#772)
    assert "RECOMMENDATION BY INCOME SCENARIO (" not in text
    assert "✅ No shortfall" not in text
    _said_everywhere(console, text, "The only scenario: the plan ranked first by net benefit "
                     "leaves bills unpaid from year 6 of the projection, $")


def test_paid_bills_are_said_too(console):
    text = console(78_000)
    assert _ruin(text) == "no"
    assert "RUNWAY" not in text
    assert "✅ No shortfall" in text
    _said_everywhere(console, text, "The only scenario: the plan ranked first by net benefit "
                     "pays its bills in every year of the projection.")


def test_an_unchecked_household_gets_the_reason(console):
    text = console(None)
    assert "SOLVENCY NOT CHECKED" in text
    assert "living costs are not declared" in text
    assert "RUNWAY NOT CHECKED" not in text
    _said_everywhere(console, text, "The only scenario: the check could not tell whether the plan "
                     "ranked first by net benefit pays its bills.")


def test_retirement_withdrawals_that_last_dont_hide_an_unpaid_bill(console):
    # The bill empties the accounts in 2028, and the pay fills them again before retirement.
    text = console(78_000, bill=3_000_000)
    assert "leaves bills unpaid from year 3" in text
    assert "✅" not in text.split("DECUMULATION SHORTFALL", 1)[1].split("STRATEGY", 1)[0]
    assert "This covers only those withdrawals: a plan here leaves other bills unpaid." in text


@pytest.mark.parametrize("budget, heading", [
    (78_000, "RUNWAY — months to insolvency"), (None, "RUNWAY NOT CHECKED")])
def test_an_income_shock_gets_its_runway(console, budget, heading):
    assert heading in console(budget, [JOB_LOSS])


def test_the_verdict_is_about_the_plan_ranked_first(console):
    # This objective puts a plan that pays its bills first. The highest net benefit belongs
    # to a plan that doesn't, and the files rank by net benefit.
    text = console(178_000, every_plan=True, options=("--objective", "max_probability_success"))
    ranked = text.split("RANKED STRATEGIES", 1)[1]
    first = next(line for line in ranked.splitlines() if line.startswith("  1  "))
    assert first.split()[1] == "no_readvance"
    assert _ruin(text) == "no"
    assert ("the plan ranked first by max_probability_success pays its bills in every year of the "
            "projection.") in text
    for report in console.files.values():
        assert "the plan ranked first by net benefit leaves bills unpaid from year 50" in report
