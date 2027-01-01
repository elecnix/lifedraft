#!/usr/bin/env python3
"""The sweeps and Monte Carlo of ``compare-scenarios`` test the plan they name
(https://github.com/elecnix/lifedraft/issues/591).

Each one used to rebuild a plan from its printed row. The allocation strategy
and the retirement age were lost on the way, so another plan was simulated under
the first plan's label.

These tests run the real functions and the real engine. They record every plan
that ``evaluate_overlay`` receives and compare it with the chosen plan over
``dataclasses.fields(ScenarioOverlay)``, so a field added later is covered too.
A check on the figure alone could pass by coincidence.

The household is fabricated: round numbers and role names only.
"""

import csv
import json
import math
from copy import deepcopy
from dataclasses import MISSING, fields

import pytest

import simulate
from config_access import resolve_return_rate
from objective import MAX_NET_BENEFIT
from ranking import rank_results
from scenario_overlay import ScenarioOverlay, apply_ltv_overlay, build_overlay_config
from scipy_optimizer import ScipyOptimizer
from simulation_config import SimulationConfig

DECLARED_RETURN = 0.06
DECLARED_RATE = 0.05

FIRST_STRATEGY = {
    "id": "first", "label": "First", "rrsp_pct": 0.1, "spousal_rrsp_pct": 0.0,
    "tfsa_pct": 0.1, "fhsa_pct": 0.0, "resp_pct": 0.0, "non_reg_pct": 0.8,
    "prioritize_readvanceable": False, "deduct_later": False,
}
CHOSEN_STRATEGY = {
    "id": "chosen", "label": "Chosen", "rrsp_pct": 0.7, "spousal_rrsp_pct": 0.1,
    "tfsa_pct": 0.2, "fhsa_pct": 0.0, "resp_pct": 0.0, "non_reg_pct": 0.0,
    "prioritize_readvanceable": False, "deduct_later": False,
}


def _household():
    """Two adults who retire at 65 by default, within a 12-year projection."""
    return {
        "family": {
            "members": [
                {"role": "primary", "gross_income": 120000, "birth_year": 1964,
                 "retirement_age": 65, "rrsp_room_accumulated": 50000,
                 "tfsa_room_accumulated": 40000},
                {"role": "spouse", "gross_income": 60000, "birth_year": 1966,
                 "retirement_age": 65, "rrsp_room_accumulated": 20000,
                 "tfsa_room_accumulated": 30000},
            ],
            "children": [],
        },
        "property": {
            "house_value": 800000, "mortgage_balance": 200000,
            "mortgage_rate": DECLARED_RATE, "margin_available": 100000,
            "heloc_rate": 0.06, "ltv_max": 0.80, "heloc_readvance": True,
            "refinance_amortization_years": 25,
        },
        "accounts": {"resp_current_balance": 0},
        "savings": {"rate": 0.20},
        # No assumptions.investment_return: the return is declared through
        # return_model, as every contract document declares it.
        "assumptions": {
            "start_year": 2026, "projection_years": 12, "inflation": 0.02,
            "emergency_reserve": {
                "target_months": 0, "held_in": "non_reg",
                "instrument": "hisa", "rate": 0.02, "primary_share": 1.0,
            },
        },
        "return_model": {"type": "fixed", "rate": DECLARED_RETURN},
        "retirement": {},
    }


def _chosen_overlay(**changes):
    values = dict(
        label="Chosen plan", mortgage_rate=DECLARED_RATE, retirement_age=70)
    values.update(changes)
    return ScenarioOverlay(**values)


#: A value other than the default for every overlay field a swept plan can carry.
FULL_OVERLAY = dict(
    cash_out=50000.0, primary_income=130000, spouse_income=70000,
    mortgage_rate=0.045, use_readvanceable=True, deduct_later=True,
    investment_return=0.055, ltv=0.3125, inflation=0.03, salary_growth=0.01,
    retirement_age=70, refinance_amortization_years=20,
    emergency_reserve_months=3.0, draw_fraction=0.5, cpp_share=0.5,
    pension_split_pct=0.25,
    deposit_product={
        "id": "deposit", "label": "Deposit", "account_kind": "non_reg",
        "fund_amount": 10000.0, "funding_source": "non_reg",
        "rate_schedule": [{"rate": 0.02}], "tax_character": "interest",
    },
)


def _ranked(rows):
    return rank_results(rows, MAX_NET_BENEFIT)


def _row(household, **changes):
    return simulate.evaluate_overlay(
        household, _chosen_overlay(**changes), strategy_alloc=CHOSEN_STRATEGY)


@pytest.fixture
def evaluated(monkeypatch):
    """Every (overlay, strategy, result) that reaches the real evaluation, and
    the households they were evaluated on, as ``calls.households``."""
    class Calls(list):
        """The calls, with the household of each one alongside."""

    calls = Calls()
    calls.households = []
    real = simulate.evaluate_overlay

    def spy(base_cfg, overlay, strategy_alloc=None, **options):
        result = real(base_cfg, overlay, strategy_alloc=strategy_alloc, **options)
        calls.append((overlay, strategy_alloc, result))
        calls.households.append(base_cfg)
        return result

    monkeypatch.setattr(simulate, "evaluate_overlay", spy)
    return calls


def _return_sweep(household, rows):
    simulate.run_sensitivity(household, _ranked(rows), return_range=[0.04])


def _rate_sweep(household, rows):
    simulate.run_mortgage_sensitivity(household, _ranked(rows), rate_range=[0.07])


def _monte_carlo(household, rows):
    simulate.run_monte_carlo(household, _ranked(rows), n_paths=2)


TESTS_OF_A_PLAN = [
    pytest.param(_return_sweep, "investment_return", id="return-sweep"),
    pytest.param(_rate_sweep, "mortgage_rate", id="mortgage-rate-sweep"),
    pytest.param(_monte_carlo, "investment_return", id="monte-carlo"),
]


def _differences(chosen, simulated, under_test):
    """{field: (chosen, simulated)} for every overlay field that must match."""
    return {
        f.name: (getattr(chosen, f.name), getattr(simulated, f.name))
        for f in fields(ScenarioOverlay)
        if f.name != under_test
        and getattr(chosen, f.name) != getattr(simulated, f.name)
    }


def test_full_overlay_covers_every_field():
    """A new ScenarioOverlay field must get a value in FULL_OVERLAY, or the
    identity tests below would compare its default with its default."""
    # The sweeps only take rows that cash no RESP in, so that one stays at 0.
    expected = {f.name for f in fields(ScenarioOverlay)} - {"label", "resp_cash_out"}
    assert set(FULL_OVERLAY) == expected
    defaults = {f.name: f.default for f in fields(ScenarioOverlay)
                if f.default is not MISSING}
    at_default = [n for n, v in FULL_OVERLAY.items() if v == defaults[n]]
    assert at_default == []


@pytest.mark.parametrize("run, under_test", TESTS_OF_A_PLAN)
@pytest.mark.parametrize("changes", [
    pytest.param({}, id="retires-at-70"),
    pytest.param(FULL_OVERLAY, id="every-field-set"),
])
def test_simulates_the_plan_it_names(evaluated, run, under_test, changes):
    household = _household()
    chosen = _chosen_overlay(**changes)
    row = _row(household, **changes)
    evaluated.clear()

    run(household, [row])

    assert evaluated, "the test simulated nothing"
    for overlay, strategy, _ in evaluated:
        assert _differences(chosen, overlay, under_test) == {}
        assert strategy == CHOSEN_STRATEGY


@pytest.mark.parametrize("run, under_test", TESTS_OF_A_PLAN)
def test_break_even_and_every_scenario_keep_their_own_plan(evaluated, run, under_test):
    """With two plans, each is tested as itself, in every field. The
    mortgage-rate sweep also searches a break-even rate for each one."""
    household = _household()
    plans = {
        "Chosen plan": (_chosen_overlay(**FULL_OVERLAY), CHOSEN_STRATEGY),
        "Other plan": (_chosen_overlay(
            **{**FULL_OVERLAY, "retirement_age": 67, "draw_fraction": 0.25,
               "label": "Other plan"}), FIRST_STRATEGY),
    }
    rows = [simulate.evaluate_overlay(household, overlay, strategy_alloc=strategy)
            for overlay, strategy in plans.values()]
    before = deepcopy(plans)
    evaluated.clear()
    evaluated.households.clear()

    run(household, rows)

    assert {overlay.label for overlay, _, _ in evaluated} == set(plans)
    if under_test == "mortgage_rate":
        # One swept rate per plan, and the rest from its break-even search.
        labels = [overlay.label for overlay, _, _ in evaluated]
        assert all(labels.count(label) > 1 for label in plans)
    for overlay, strategy, _ in evaluated:
        chosen, chosen_strategy = plans[overlay.label]
        assert _differences(chosen, overlay, under_test) == {}
        assert strategy == chosen_strategy
    # On the household itself: one that already has the plan applied would book
    # its cash-out twice. Only Monte Carlo changes it, to set the drawn returns.
    # The next test of the same rows needs the plans intact.
    if run is _monte_carlo:
        declared = {**household, "return_model": None}
        assert all({**h, "return_model": None} == declared for h in evaluated.households)
    else:
        assert all(h is household for h in evaluated.households)
    assert plans == before


def test_return_sweep_tests_the_returns_it_names():
    household = _household()
    swept = simulate.run_sensitivity(
        household, _ranked([_row(household)]), return_range=[0.04, 0.08])
    assert [r["label"] for r in swept] == ["r=4% | Chosen plan", "r=8% | Chosen plan"]
    assert [r["sensitivity_return"] for r in swept] == [0.04, 0.08]
    assert [r["candidate"].overlay.investment_return for r in swept] == [0.04, 0.08]
    assert swept[0]["net_benefit"] < swept[1]["net_benefit"]


@pytest.mark.parametrize("run", [
    pytest.param(lambda h, r: simulate.run_sensitivity(
        h, _ranked(r), return_range=[DECLARED_RETURN]), id="return-sweep"),
    pytest.param(lambda h, r: simulate.run_mortgage_sensitivity(
        h, _ranked(r), rate_range=[DECLARED_RATE]), id="mortgage-rate-sweep"),
    pytest.param(lambda h, r: simulate.run_monte_carlo(
        h, _ranked(r), n_paths=1, return_sigma=0.0), id="monte-carlo"),
])
def test_own_value_gives_back_the_plans_own_figure(evaluated, run):
    household = _household()
    row = _row(household)
    evaluated.clear()

    run(household, [row])

    assert [r["net_benefit"] for _, _, r in evaluated] == [
        pytest.approx(row["net_benefit"], rel=1e-9)]


def _monte_carlo_centre(evaluated, household, row):
    """The return every year uses once the volatility is zero."""
    evaluated.clear()
    evaluated.households.clear()
    simulate.run_monte_carlo(household, _ranked([row]), n_paths=1, return_sigma=0.0)
    (overlay, _, _), = evaluated
    simulated, = evaluated.households
    plan = build_overlay_config(simulated, overlay)
    centre, = {resolve_return_rate(plan, year) for year in range(12)}
    return centre


STOCHASTIC = {"type": "stochastic", "mean": 0.05, "sigma": 0.1, "seed": 7, "n_years": 40}


@pytest.mark.parametrize("return_model, mean", [
    ({"type": "fixed", "rate": 0.06}, 0.06),
    ({"type": "fixed", "rate": 0.0}, 0.0),
    # The declared mean, not the model's random draw for the first year.
    (STOCHASTIC, 0.05),
    ({"type": "mean_reverting", "long_term_mean": 0.05, "reversion_speed": 0.3,
      "volatility": 0.02, "initial": 0.09, "seed": 7}, 0.05),
    # The mean of the declared path over the 12 projected years.
    ({"type": "variable", "rates": [0.02] * 6, "fallback": 0.06}, 0.04),
    ({"type": "stressed", "baseline_rate": 0.0, "crash_year": 2,
      "crash_pct": 0.24, "recovery_years": 0}, -0.02),
])
def test_monte_carlo_mean_is_the_declared_return(evaluated, return_model, mean):
    household = _household()
    household["return_model"] = return_model
    centre = _monte_carlo_centre(evaluated, household, _row(household))
    assert centre == pytest.approx(mean)


def test_monte_carlo_draws_are_centred_on_the_declared_return(monkeypatch):
    """At the default 15% volatility. Only the draws are under test here, so
    the engine is left out to afford enough of them."""
    household = _household()
    row = _row(household)
    draws = []

    def record(base_cfg, overlay, strategy_alloc=None):
        draws.extend(base_cfg["return_model"]["rates"])
        return {"net_benefit": 0.0}

    monkeypatch.setattr(simulate, "evaluate_overlay", record)
    simulate.run_monte_carlo(household, _ranked([row]), n_paths=500)
    # 6,000 draws, so the standard error is 0.21 points. A lognormal without its
    # volatility correction would sit 1.2 points too high.
    assert math.fsum(draws) / len(draws) == pytest.approx(DECLARED_RETURN, abs=0.006)


def test_monte_carlo_mean_is_the_plans_own_return_when_it_sets_one(evaluated):
    household = _household()
    row = _row(household, investment_return=0.03)
    assert _monte_carlo_centre(evaluated, household, row) == pytest.approx(0.03)


def test_monte_carlo_refuses_a_household_without_a_declared_return():
    household = _household()
    row = _row(household)
    del household["return_model"]
    with pytest.raises(ValueError, match="no investment return"):
        simulate.run_monte_carlo(household, _ranked([row]), n_paths=1)


@pytest.mark.parametrize("missing", [{}, {"candidate": None}], ids=["absent", "null"])
@pytest.mark.parametrize("run, under_test", TESTS_OF_A_PLAN)
def test_row_without_its_candidate_raises(run, under_test, missing):
    """A row that can't say which plan it came from is refused, even though it
    names a strategy: the first strategy never stands in for it."""
    household = _household()
    bare = {"label": "Bare row", "net_benefit": 1000.0, "resp_cash_out": 0,
            "strategy_id": "chosen", "cash_out": 0.0, "mortgage_rate": DECLARED_RATE,
            "retirement_age": 70, "objective_name": MAX_NET_BENEFIT.name,
            "objective_score": 1000.0, "exhausted": False, **missing}
    with pytest.raises(ValueError, match="Bare row.*candidate"):
        run(household, [bare])


def _optimize_rows(household, use_readvanceable, deduct_later):
    return simulate.run_scipy_optimization(
        household, {"strategy": [FIRST_STRATEGY, CHOSEN_STRATEGY],
                    "sm_options": [use_readvanceable],
                    "deduct_later_options": [deduct_later]}, MAX_NET_BENEFIT)


@pytest.mark.parametrize("refinances, loan", [
    pytest.param(False, {}, id="keeps-its-loan"),
    # A paid-off house: any LTV the optimizer picks above 0 is a new loan.
    pytest.param(True, {"mortgage_balance": 0, "mortgage_rate": 0.04,
                        "refinance_amortization_years": 20}, id="refinances"),
])
def test_optimize_rows_carry_the_plan_the_optimizer_scored(monkeypatch, refinances, loan):
    """Rows from ``--optimize`` name a real plan too: the current mortgage of
    each strategy, and the loan the optimizer scored for it."""
    household = _household()
    household["property"].update(loan)
    scored = []
    real = ScipyOptimizer.optimize

    def record(self, *args, **kwargs):
        found = real(self, *args, **kwargs)
        scored.extend(found)
        return found

    monkeypatch.setattr(ScipyOptimizer, "optimize", record)
    rows, refused = _optimize_rows(household, True, True)
    assert refused == []
    current, refinanced = rows[:2], rows[2:]
    assert [r["strategy_id"] for r in current] == ["first", "chosen"]
    base = SimulationConfig.from_dict(household)
    # A search that ends without a loan ended on the current mortgage.
    borrowed = {
        strategy: found for strategy, found in zip(("first", "chosen"), scored)
        if apply_ltv_overlay(base, found.optimal_params["ltv"]).cash_out > 0}
    assert bool(borrowed) is refinances
    assert [r["strategy_id"] for r in refinanced] == list(borrowed)
    loans = [(row, base, {}) for row in current]
    for row, found in zip(refinanced, borrowed.values()):
        expected = apply_ltv_overlay(base, found.optimal_params["ltv"])
        loans.append((row, expected, {
            "cash_out": expected.cash_out, "ltv": expected.ltv_max,
            "refinance_amortization_years": base.refinance_amortization_years}))
    for row, expected, refinance in loans:
        candidate = row["candidate"]
        assert candidate.strategy_alloc["id"] == row["strategy_id"]
        # The optimizer searches the LTV alone and draws nothing on the line.
        assert candidate.overlay == ScenarioOverlay(
            label=row["label"], mortgage_rate=expected.mortgage_rate,
            use_readvanceable=True, deduct_later=True, **refinance)
        derived = SimulationConfig.from_dict(
            build_overlay_config(household, candidate.overlay))
        for name in ("mortgage_balance", "mortgage_rate", "cash_out",
                     "margin_available", "amortization_years"):
            assert getattr(derived, name) == pytest.approx(getattr(expected, name)), name
    for row, found in zip(refinanced, borrowed.values()):
        assert row["net_benefit"] == pytest.approx(found.score, rel=1e-9)


def test_optimize_rows_carry_their_own_choices():
    rows, _ = simulate.run_scipy_optimization(
        _household(), {"strategy": [CHOSEN_STRATEGY], "sm_options": [True, False],
                       "deduct_later_options": [True, False]}, MAX_NET_BENEFIT)
    choices = [(r["candidate"].overlay.use_readvanceable,
                r["candidate"].overlay.deduct_later) for r in rows]
    assert choices == [(True, True), (True, False), (False, True), (False, False)]
    assert choices == [(r["use_readvanceable"], r["deduct_later"]) for r in rows]


def test_optimize_rows_are_swept_as_themselves(evaluated):
    household = _household()
    rows, _ = _optimize_rows(household, False, False)
    chosen = [r for r in rows if r["label"].startswith("Chosen")]
    evaluated.clear()
    _return_sweep(household, chosen)
    assert [s["id"] for _, s, _ in evaluated] == ["chosen"]


def test_exports_name_the_strategy_and_leak_no_object(tmp_path):
    household = _household()
    row = _row(household, ltv=0.25)

    csv_path = tmp_path / "rows.csv"
    simulate.export_csv(_ranked([row]), str(csv_path))
    with open(csv_path, newline="") as f:
        assert [r["strategy_id"] for r in csv.DictReader(f)] == ["chosen"]

    json_path = tmp_path / "rows.json"
    simulate.export_json(_ranked([row]), household, str(json_path))
    (exported,) = json.loads(json_path.read_text())["results"]
    assert exported["strategy_id"] == "chosen"
    assert set(row) - set(exported) == {"candidate"}

    html_path = tmp_path / "rows.html"
    simulate.export_html(_ranked([row]), household, str(html_path))
    for path in (csv_path, json_path, html_path):
        text = path.read_text()
        assert "ScenarioOverlay(" not in text and "Candidate(" not in text


def test_declared_return_survives_a_sweep():
    """The sweeps write the tested return on a copy, never on the household."""
    household = _household()
    _return_sweep(household, [_row(household)])
    assert household["return_model"] == {"type": "fixed", "rate": DECLARED_RETURN}
