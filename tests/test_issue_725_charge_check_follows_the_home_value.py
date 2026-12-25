"""The yearly charge check must accept what the yearly rules allow (#725).

A home that gains value secures more, so its line of credit may pass 65% of the
home's original value. A home that loses value doesn't put its old debt in
breach, but the mortgage and the home-equity line can't rise over the limit of
that year's value.
All figures are made up.
"""
import json
import os
import sys
from dataclasses import replace

import pytest

import output_paths
import simulate
from countries.canada.adapter import CanadaAdapter
from countries.canada.strategies import STRATEGY_BALANCED
from optimizer import GridOptimizer
from rules_leverage import _principal_value_for_year
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import run_invariant, run_path_ctx

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")

_HOME = 500_000
_REVOLVING = 'heloc_within_revolving_limit'  # 65% of the home's value
_ALL_SECURED = 'total_secured_debt_within_charge_limit'  # 80%


def _config(rate):
    """A $390,000 mortgage paid off in 10 years. Each dollar repaid is borrowed
    again on the line, which passes $325,000, 65% of $500,000, near the end."""
    return SimulationConfig(
        projection_years=10, start_year=2026, house_value=_HOME, appreciation_rate=rate,
        mortgage_balance=390_000, amortization_years=10, mortgage_rate=0.05,
        heloc_rate=0.055, margin_available=10_000, heloc_readvance=True,
        investment_return=0.06, savings_rate=0.10,
        family_members=[
            {'role': 'primary', 'birth_year': 1980, 'gross_income': 200_000,
             'retirement_age': 65, 'rrsp_room_accumulated': 0,
             'tfsa_room_accumulated': 20_000}])


def _run(config, readvance=True):
    return FamilySimulation(config, adapter=CanadaAdapter(config),
                            use_readvanceable=readvance).run()


_SHORTFALL = {
    # One bill in 2026, larger than the year's cash. The engine borrows for it on
    # the secured line of credit first.
    'expense_segments': [{'description': 'Repairs', 'amount': 180_000, 'from': '2026-01-01',
                          'to': '2027-01-01', 'non_discretionary': True}],
    'credit_facility_limit': 80_000, 'credit_facility_rate': 0.07,
    'credit_facility_rate_type': 'variable', 'credit_facility_secured': True,
}

# What each household changes from ``_config``, and whether it borrows its
# repaid principal again. The home's yearly rate is given by the test.
_HOUSEHOLDS = {
    'mortgage at the limit': (False, dict(
        mortgage_balance=400_000, amortization_years=25, margin_available=0)),
    'mortgage at the limit, borrowing again': (True, dict(
        mortgage_balance=400_000, amortization_years=25, margin_available=0)),
    'line close to 65%': (False, dict(
        mortgage_balance=60_000, amortization_years=25, margin_available=0,
        heloc_opening_balance=320_000, capitalize_interest=False,
        # Otherwise each RRSP refund pays the line down.
        hold_borrow_to_invest_draw=True)),
    'secured line of credit': (False, dict(
        mortgage_balance=300_000, amortization_years=25, margin_available=0, **_SHORTFALL)),
}


def _household(name, rate):
    readvance, changes = _HOUSEHOLDS[name]
    return replace(_config(rate), **changes), readvance


def _over(config, results, share):
    """The years whose debt is over the limit of that year's value."""
    return [config.start_year + i for i, r in enumerate(results)
            if r.heloc_balance + (r.mortgage_balance + r.credit_facility_balance
                                  if share == 0.80 else 0)
            > _limit(config, i, share) + 1]


def _limit(config, index, share):
    return share * _principal_value_for_year(config, config.start_year + index)


def test_a_line_that_grows_with_the_home_is_simulated_to_the_end():
    config = _config(0.03)
    results = _run(config)
    assert len(results) == 10
    assert max(r.heloc_balance for r in results) > 0.65 * _HOME, (
        "this household's line no longer passes 65% of the original value; "
        "pick one that does")
    for i, r in enumerate(results):
        assert r.heloc_balance <= _limit(config, i, 0.65) + 1


def test_the_optimizer_accepts_the_same_household():
    """The two ways of running years share the check, and must agree."""
    config = _config(0.03)
    years, _ = GridOptimizer(config)._run_simulation(
        config, STRATEGY_BALANCED, use_readvanceable=True, lump_sum=0.0)
    assert max(r.heloc_balance for r in years) > 0.65 * _HOME


@pytest.mark.parametrize("name, share", [(_REVOLVING, 0.65), (_ALL_SECURED, 0.80)])
def test_a_debt_over_the_limit_of_the_grown_value_is_still_caught(name, share):
    """The engine's own last year, with the line moved to either side of the
    limit for that year's value."""
    config = _config(0.03)
    results = _run(config)
    limit = _limit(config, 9, share)
    for over, caught in ((-10, 0), (10, 1)):
        line = limit + over - (results[-1].mortgage_balance if share == 0.80 else 0)
        moved = [*results[:-1], replace(results[-1], heloc_balance=line)]
        violations = run_invariant(name, moved, run_path_ctx(config))
        assert len(violations) == caught
        assert all(v.year == 2035 and f"{limit:,.2f}" in v.message for v in violations)


@pytest.mark.parametrize("rate", [None, 0.0])
def test_without_a_growth_rate_the_limits_do_not_move(rate):
    config = _config(rate)
    results = _run(config)
    assert max(r.heloc_balance for r in results) <= 325_000 + 1
    for name, limit, mortgage in ((_REVOLVING, 325_000, 0),
                                  (_ALL_SECURED, 400_000, results[-1].mortgage_balance)):
        for over, caught in ((-10, 0), (10, 2)):
            # The last two years, with a debt that doesn't change between them.
            moved = [*results[:-2], *(
                replace(results[-1], heloc_balance=limit + over - mortgage)
                for _ in range(2))]
            assert len(run_invariant(name, moved, run_path_ctx(config))) == caught


@pytest.mark.parametrize("name, share", [
    ('mortgage at the limit', 0.80),
    ('mortgage at the limit, borrowing again', 0.80),
    ('line close to 65%', 0.65),
])
def test_old_debt_on_a_home_that_loses_value_is_not_a_breach(name, share):
    config, readvance = _household(name, -0.05)
    results = _run(config, readvance)
    assert len(results) == 10
    assert _over(config, results, share), (
        "this household no longer owes more than the limit of the year; pick one that does")


def test_what_a_full_secured_line_of_credit_owes_is_an_old_debt():
    """Its interest is not added to it any more (#745)."""
    config, readvance = _household('secured line of credit', -0.05)
    results = _run(config, readvance)
    credit = [r.credit_facility_balance for r in results]
    assert credit == [80_000] * 10, "the bill no longer fills this household's line"
    assert _over(config, results, 0.80), (
        "this household no longer owes more than the limit of the year; pick one that does")


@pytest.mark.parametrize("household, name, share", [
    ('line close to 65%', _REVOLVING, 0.65),
    ('mortgage at the limit, borrowing again', _ALL_SECURED, 0.80),
])
def test_borrowing_over_the_limit_of_a_home_that_lost_value_is_caught(household, name, share):
    """The engine's own years, with the line raised in 2030 and after."""
    config, readvance = _household(household, -0.05)
    results = _run(config, readvance)
    assert 2030 in _over(config, results, share)
    assert results[4].heloc_balance == pytest.approx(results[3].heloc_balance, abs=1e-6)
    for raised, years in ((0.005, []), (0.02, [2030]), (1_000, [2030])):
        moved = results[:4] + [replace(r, heloc_balance=r.heloc_balance + raised)
                               for r in results[4:]]
        violations = run_invariant(name, moved, run_path_ctx(config))
        assert [v.year for v in violations] == years
        assert all(f"{_limit(config, 4, share):,.2f}" in v.message
                   and "the home's value that year" in v.message for v in violations)


def _rising_home():
    """The example with a home that gains 3% a year, and a $460,000 mortgage paid
    off in 10 years: the line passes $422,500, 65% of $650,000."""
    return _document(0.03, 460_000, {"years": 10, "payment_monthly": 4_767}, 60_000, 0)


def _falling_home():
    """The example with a home that loses 5% a year, a $60,000 mortgage and
    $410,000 drawn on the line, close to $422,500, 65% of $650,000."""
    return _document(-0.05, 60_000, {"years": 10, "payment_monthly": 622}, 420_000, 410_000)


def _document(rate, owed, amortization, limit, drawn):
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    doc["properties"][0]["appreciation_rate"] = rate
    mortgage = next(x for x in doc["liabilities"] if x["kind"] == "mortgage")
    line = next(x for x in doc["liabilities"] if x["kind"] == "heloc")
    mortgage["balance"]["amount"] = owed
    mortgage["amortization"] = amortization
    line["limit"] = limit
    line["balance"]["amount"] = drawn
    decisions = doc["decisions"]
    decisions["horizon"]["until_age"] = 57
    decisions["income"] = decisions["income"][:1]
    choices = decisions["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = [
        {"id": "keep", "label": "No refinance", "cash_out": 0, "amortization_years": 10}]
    return doc


def _ranked(doc, tmp_path, monkeypatch, capsys):
    source, report = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(doc))
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                      "--json", str(report), "--top-n", "5"])
    simulate.main()
    capsys.readouterr()
    ranked = json.loads(report.read_text())
    assert ranked["refused"] == []
    assert ranked["results"]
    return [[y["heloc_balance"] for y in r["year_by_year"]] for r in ranked["results"]]


def test_compare_scenarios_ranks_a_household_whose_home_gains_value(
        tmp_path, monkeypatch, capsys):
    lines = _ranked(_rising_home(), tmp_path, monkeypatch, capsys)
    assert max(max(years) for years in lines) > 0.65 * 650_000, (
        "no plan's line passes 65% of the original value; pick a household whose does")


def test_compare_scenarios_ranks_a_household_whose_home_loses_value(
        tmp_path, monkeypatch, capsys):
    for years in _ranked(_falling_home(), tmp_path, monkeypatch, capsys):
        assert any(line > 0.65 * 650_000 * 0.95 ** i + 1 for i, line in enumerate(years)), (
            "this plan's line is never over 65% of the year's value")


def test_the_interest_of_the_home_equity_line_leaves_room_for_the_line_of_credit():
    """Both lines add their interest. The home-equity line's comes first, and stops when
    the three debts reach 80% of the home: 400,000. It must count what the line of
    credit owes this year, not what it owed at the start of the year."""
    config = replace(
        _config(0.0), mortgage_balance=240_000, amortization_years=25, margin_available=0,
        heloc_opening_balance=95_000, capitalize_interest=True,
        **{**_SHORTFALL, 'credit_facility_limit': 150_000,
           'expense_segments': [{**_SHORTFALL['expense_segments'][0], 'amount': 140_000}]})
    years = _run(config, readvance=False)
    # Part of the home-equity line is repaid later in the year, so this adds its interest
    # to what it owed at the start.
    owed = [now.mortgage_balance + before.heloc_balance + now.heloc_interest_capitalized
            + now.credit_facility_balance for before, now in zip(years, years[1:])]
    assert max(owed) == pytest.approx(400_000, abs=1)
