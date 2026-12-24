"""A plan's savings shares reach the engine whole (issue #607).

``compare-scenarios`` copied the shares by hand in three places, and dropped some
of the shares for a child's own savings in each. Here every share has its own
value, so one that is dropped or swapped shows. The names come from
``AllocationStrategy`` itself, so a share added there is tested too.
"""
from dataclasses import fields

import pytest

import scenario_discovery
import simulate
from countries.canada import strategies
from objective import MAX_NET_BENEFIT
from optimizer import Optimizer
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from strategy import AllocationStrategy
from test_issue_591_sweep_same_plan import _household

_SHARES = {
    name: (position + 1) / 100 for position, name in enumerate(
        field.name for field in fields(AllocationStrategy) if field.name.endswith("_pct"))}
_PLAN = {"id": "mine", "label": "My plan", "prioritize_readvanceable": False,
         "deduct_later": False, **_SHARES}


@pytest.fixture
def simulated(monkeypatch):
    """The shares of each plan the engine ran."""
    ran = []
    run = FamilySimulation.run

    def spy(self, *args, **kwargs):
        ran.append({name: getattr(self.strategy, name) for name in _SHARES})
        return run(self, *args, **kwargs)

    monkeypatch.setattr(FamilySimulation, "run", spy)
    return ran


def test_the_children_have_shares_of_their_own():
    assert {"child_tfsa_pct", "child_fhsa_pct", "child_rrsp_pct",
            "child_non_reg_pct"} < set(_SHARES)
    assert len(set(_SHARES.values())) == len(_SHARES) >= 10


def test_the_ranked_plan_keeps_every_share(simulated):
    household = _household()
    anchors = {**scenario_discovery.discover_anchors(household), "strategy": [_PLAN]}
    first = simulate.build_all_overlays(household, anchors)[0]
    simulate.evaluate_overlay(household, first["overlay"], first["strategy_alloc"])
    assert simulated == [_SHARES]


def test_the_search_keeps_every_share(simulated, monkeypatch):
    """--optimize scores a plan many times in its own loop, then evaluates what
    it found as the grid does. Both must run the same plan."""
    searched = []
    run = Optimizer._run_simulation

    def spy(self, config, strategy, **options):
        searched.append({name: getattr(strategy, name) for name in _SHARES})
        return run(self, config, strategy, **options)

    monkeypatch.setattr(Optimizer, "_run_simulation", spy)
    simulate.run_scipy_optimization(
        _household(), {"strategy": [_PLAN], "sm_options": [False],
                       "deduct_later_options": [False]}, MAX_NET_BENEFIT)
    assert searched and all(shares == _SHARES for shares in searched)
    assert simulated and all(shares == _SHARES for shares in simulated)


@pytest.mark.parametrize("declared", [True, False])
def test_a_discovered_plan_keeps_every_share(monkeypatch, declared):
    household = _household()
    if declared:
        household["strategies"] = {"mine": {"name": "My plan", **_PLAN}}
    else:
        monkeypatch.setattr(strategies, "discover_strategies",
                            lambda *args, **kwargs: {"mine": AllocationStrategy(**_SHARES)})
    plan = next(plan for plan in scenario_discovery.discover_anchors(household)["strategy"]
                if plan["id"] == "mine")
    assert {name: plan[name] for name in _SHARES} == _SHARES


def test_a_plan_with_a_missing_share_is_refused():
    """It used to get an invented one, such as 35% to the RRSP."""
    plan = {name: value for name, value in _PLAN.items()
            if name not in ("rrsp_pct", "child_non_reg_pct")}
    with pytest.raises(ValueError, match="'My plan'.*: rrsp_pct, child_non_reg_pct"):
        simulate.evaluate_overlay(_household(), ScenarioOverlay(label="Any"), plan)
