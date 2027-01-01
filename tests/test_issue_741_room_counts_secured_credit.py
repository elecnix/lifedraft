"""Issue #741: the room to borrow against the home ignored what is owed on a
line of credit that the home also secures.

The home is worth $500,000 in every year, so all the debt it secures has to stay
within $400,000. One very large bill in 2027 draws the line of credit to its
limit, which still fits. In the years after it, the home-equity line kept growing
as if nothing were owed there, and the yearly check stopped the command.

Nobody saves, so no tax refund repays the home-equity line. All figures are made up.
"""

import json
import sys
from types import SimpleNamespace

import pytest

import output_paths
import rules_leverage
import simulate
import trajectory_invariants
from charge_limits import charge_room_for_readvance
from test_compare_scenarios_ranking import _doc

CHARGE = 400_000
CHECK = "total_secured_debt_within_charge_limit"

# The mortgage falls by about $6,000 a year, and the plan borrows it again.
RE_BORROWS = {"re_borrows": True, "mortgage": 299_000, "line": (1_000, 0),
              "credit": 100_000}
# The line is fully drawn, and its unpaid interest is added to it.
ADDS_INTEREST = {"adds_interest": True, "mortgage": 200_000, "line": (100_000, 100_000),
                 "credit": 90_000}
CREDIT_RATE = 0.03


def household(*, mortgage, line, credit, re_borrows=False, adds_interest=False,
              bill_year=2027, secured=True):
    """``line`` is (limit, drawn), and ``credit`` the limit of the line of credit."""
    doc = _doc(until_age=52, heloc=True, mortgage=mortgage)
    home, = (p for p in doc["properties"] if p["kind"] == "principal")
    home["value"]["amount"] = CHARGE / 0.8
    debts = {x["kind"]: x for x in doc["liabilities"]}
    debts["mortgage"].update(rate=0.05, amortization={
        "years": 25, "payment_monthly": round(mortgage * 0.00585)})
    debts["heloc"].update(limit=line[0], rate=0.055, capitalize_interest=adds_interest,
                          readvanceable=re_borrows)
    debts["heloc"]["balance"]["amount"] = line[1]
    debts["line_of_credit"].update(limit=credit, rate=CREDIT_RATE,
                                   collateral=home["id"] if secured else None)
    doc["decisions"]["mortgage"].update(
        renewal_options=[{"id": "same", "label": "Same rate", "rate": 0.05,
                          "type": "fixed", "term_years": 5}],
        refinance_options=[{"id": "none", "label": "No refinance", "cash_out": 0,
                            "amortization_years": 25}])
    doc["assumptions"]["savings_rate"] = 0
    for person in doc["people"]:
        for income in person["incomes"]:
            income["employer_rrsp_match"] = None
    doc["cash_flows"] = []
    doc["household_budget"]["expense_segments"] = [
        {"description": "One very large bill", "amount": 300_000,
         "from": f"{bill_year}-01-01", "to": f"{bill_year + 1}-01-01",
         "non_discretionary": True}]
    return doc


@pytest.fixture
def compare(tmp_path, monkeypatch):
    """Run ``compare-scenarios`` on a household. It returns the years of every
    simulated plan, and writes only under ``tmp_path``."""
    def run(doc):
        plans = []
        check = trajectory_invariants._REGISTRY[CHECK]

        def recorded(results, ctx):
            plans.append(list(results))
            return check(results, ctx)

        source, report = tmp_path / "input.json", tmp_path / "report.json"
        source.write_text(json.dumps(doc))
        monkeypatch.setitem(trajectory_invariants._REGISTRY, CHECK, recorded)
        monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
        # A winner that borrows to invest starts 1,500 simulations of its own.
        monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
        monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                          "--json", str(report)])
        simulate.main()
        assert json.loads(report.read_text())["results"]
        return plans
    return run


def secured_debt(year):
    return year.mortgage_balance + year.heloc_balance + year.credit_facility_balance


@pytest.mark.parametrize("debts, grows", [
    pytest.param(RE_BORROWS, "sm_readvanced", id="re-borrowing"),
    pytest.param(ADDS_INTEREST, "heloc_interest_capitalized", id="unpaid interest"),
])
def test_the_home_equity_line_leaves_room_for_the_secured_credit(compare, debts, grows):
    plans = compare(household(**debts))
    assert all(plan[1].credit_facility_balance == pytest.approx(debts["credit"])
               for plan in plans), "the bill of 2027 no longer draws all of the credit"
    growing = [plan for plan in plans if any(getattr(y, grows) > 0 for y in plan[2:])]
    assert growing, "the line no longer grows after the draw, so this proves nothing"
    # The line uses all the room that is left, and no more.
    assert any(max(map(secured_debt, plan[2:])) == pytest.approx(CHARGE, abs=1)
               for plan in growing)
    assert all(secured_debt(year) <= CHARGE + 0.01 for plan in plans for year in plan)


@pytest.mark.parametrize("debts", [RE_BORROWS, ADDS_INTEREST],
                         ids=["re-borrowing", "unpaid interest"])
def test_an_unsecured_credit_takes_no_room(compare, debts):
    """The same debts, without the home behind the line of credit."""
    plans = compare(household(**debts, secured=False))
    assert any(secured_debt(year) > CHARGE + 1 for plan in plans for year in plan)


def test_a_credit_with_nothing_drawn_takes_no_room(compare):
    """The debts and limits add up to $400,000. If the limit of the credit counted,
    the first year's $5,500 of interest wouldn't fit, and nothing could be borrowed
    again after it."""
    plans = compare(household(re_borrows=True, adds_interest=True, mortgage=199_000,
                              line=(101_000, 100_000), credit=100_000, bill_year=2040))
    first = [plan[0] for plan in plans]
    assert all(year.credit_facility_balance == 0 for year in first)
    assert all(year.heloc_interest_capitalized == pytest.approx(5_500) for year in first)
    assert any(year.sm_readvanced > 0 for year in first)


@pytest.mark.parametrize("debts, grows", [
    pytest.param({"re_borrows": True, "mortgage": 20_000, "line": (310_000, 300_000),
                  "credit": 30_000}, "sm_readvanced", id="re-borrowing"),
    pytest.param({"adds_interest": True, "mortgage": 20_000, "line": (280_000, 280_000),
                  "credit": 30_000}, "heloc_interest_capitalized", id="unpaid interest"),
])
def test_the_credit_takes_nothing_from_the_65_percent(compare, debts, grows):
    """The home-equity line alone may go up to $325,000. It starts 2028 under that,
    and would be over it with the credit."""
    plans = compare(household(**debts))
    growing = [plan for plan in plans if getattr(plan[2], grows) > 0]
    assert growing
    for plan in growing:
        assert plan[1].credit_facility_balance == pytest.approx(debts["credit"])
        assert plan[1].heloc_balance + plan[1].credit_facility_balance > 325_000


def test_the_room_counts_the_balance_that_solvency_books(compare):
    """The room is computed before ``solvency`` books the year's interest on the
    credit. In a year without a draw, both have to give the same amount."""
    plan = compare(household(**RE_BORROWS))[0]
    config = SimpleNamespace(credit_facility_rate=CREDIT_RATE)
    for before, year in zip(plan[1:], plan[2:]):
        assert year.solvency_shortfall == 0
        counted = rules_leverage._credit_balance_with_interest(
            SimpleNamespace(opening_credit_facility_balance=before.credit_facility_balance),
            SimpleNamespace(config=config))
        assert year.credit_facility_balance == pytest.approx(counted) != 0


@pytest.mark.parametrize("line, secured_credit, room", [
    (0, 100_000, 100_000),        # 400,000 less the mortgage and the credit
    (0, 250_000, 0),              # over the 80%: no room, never less than none
    (300_000, 0, 25_000),         # the line alone: 65% of the home is 325,000
    (300_000, 50_000, 25_000),    # which the credit doesn't count against
])
def test_the_credit_counts_against_the_80_percent_only(line, secured_credit, room):
    mortgage = 0 if line else 200_000
    assert charge_room_for_readvance(
        CHARGE / 0.8, mortgage_balance=mortgage, drawn_revolving=line,
        secured_credit=secured_credit) == pytest.approx(room)
