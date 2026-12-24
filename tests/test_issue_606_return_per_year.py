"""Issue #606: each Monte Carlo path of ``compare-scenarios`` held one random
return for the whole projection, so good and bad years never offset each other.

The household is fabricated, and it projects 12 years.
"""

import math
import statistics

import pytest

import simulate
from config_access import resolve_return_rate
from scenario_overlay import build_overlay_config
from test_issue_591_sweep_same_plan import DECLARED_RETURN, _household, _ranked, _row

YEARS = 12


@pytest.fixture
def paths(monkeypatch):
    """``run(...)`` gives the yearly returns of each path's household, once the
    plan is applied. The engine is left out, to afford many paths."""
    def run(plan_return=None, **options):
        household = _household()
        drawn = []

        def record(base_cfg, overlay, strategy_alloc=None):
            plan = build_overlay_config(base_cfg, overlay)
            drawn.append([resolve_return_rate(plan, year) for year in range(YEARS)])
            return {"net_benefit": 0.0}

        with monkeypatch.context() as patch:
            row = _row(household, investment_return=plan_return)
            patch.setattr(simulate, "evaluate_overlay", record)
            simulate.run_monte_carlo(household, _ranked([row]), **options)
        return drawn
    return run


def test_every_year_of_a_path_has_its_own_return(paths):
    drawn = paths(n_paths=5)
    assert len(drawn) == 5
    every_return = [rate for path in drawn for rate in path]
    assert len(set(every_return)) == 5 * YEARS


def test_good_and_bad_years_offset_each_other(paths):
    """One year varies by the volatility. The average of a path's 12 years varies
    by the volatility divided by the square root of 12."""
    logs = [[math.log1p(rate) for rate in path]
            for path in paths(n_paths=2000, return_sigma=0.15)]
    one_year = statistics.stdev(rate for path in logs for rate in path)
    average = statistics.stdev(statistics.fmean(path) for path in logs)
    assert one_year == pytest.approx(0.15, rel=0.05)
    assert average == pytest.approx(0.15 / math.sqrt(YEARS), rel=0.05)


def test_the_seed_reproduces_the_returns(paths):
    assert paths(n_paths=3, seed=1) == paths(n_paths=3, seed=1)
    assert paths(n_paths=3, seed=1) != paths(n_paths=3, seed=2)


def test_zero_volatility_gives_exactly_the_plans_own_figure(paths):
    assert paths(n_paths=2, return_sigma=0.0) == [[DECLARED_RETURN] * YEARS] * 2
    household = _household()
    row = _row(household)
    summary, = simulate.run_monte_carlo(
        household, _ranked([row]), n_paths=2, return_sigma=0.0)
    assert {summary[p] for p in ("p10", "p50", "p90")} == {row["net_benefit"]}


def test_a_plan_with_its_own_return_varies_around_it(paths):
    """The plan's return is the mean of the draws. It must not replace them."""
    drawn = [rate for path in paths(plan_return=0.03, n_paths=500) for rate in path]
    assert len(set(drawn)) == 500 * YEARS
    assert statistics.fmean(drawn) == pytest.approx(0.03, abs=0.006)


def test_the_engine_uses_the_return_of_every_year(monkeypatch):
    household = _household()
    row = _row(household)
    evaluate = simulate.evaluate_overlay
    calls = []

    def spy(base_cfg, overlay, strategy_alloc=None):
        calls.append((base_cfg, overlay, strategy_alloc))
        return evaluate(base_cfg, overlay, strategy_alloc=strategy_alloc)

    monkeypatch.setattr(simulate, "evaluate_overlay", spy)
    summary, = simulate.run_monte_carlo(household, _ranked([row]), n_paths=1)
    (path, overlay, strategy), = calls

    def outcome(rates):
        changed = {**path, "return_model": {**path["return_model"], "rates": rates}}
        return evaluate(changed, overlay, strategy_alloc=strategy)["net_benefit"]

    drawn = path["return_model"]["rates"]
    assert summary["p50"] == outcome(drawn)
    # The same returns in another order, then the first one held for every year.
    assert summary["p50"] != pytest.approx(outcome(drawn[::-1]))
    assert summary["p50"] != pytest.approx(outcome(drawn[:1] * YEARS))
