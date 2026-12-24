#!/usr/bin/env python3
"""
Scipy Optimizer: a search over the loan-to-value of a refinance (DP#26).

Below the loan a household already has, nothing is refinanced and every score
is the same, so a search has to look above it. The score can also fall and then
rise with the loan, so following the slope from one starting point is not
enough (#637). The search therefore scores the current loan and every 5% of the
home's value above it, up to the largest refinance the household may have, and
then refines between the neighbours of the best one. Its result is the best
point it scored, under the rule that ranks every plan: one that runs out of
money comes after one that does not, whatever its score.

A peak narrower than the space between two grid points can still be missed.

Usage:
    from scipy_optimizer import ScipyOptimizer
    from objective import MAX_NET_BENEFIT

    opt = ScipyOptimizer(base_config)
    result, = opt.optimize(objective=MAX_NET_BENEFIT)
    print(f"Best loan-to-value: {result.optimal_params['ltv']:.1%}")
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from optimizer import Optimizer, RankedScenario, RiskMeasures
from simulation import SimulationConfig, YearResult
from charge_limits import cash_out_to_reach, highest_refinance_ltv
from decumulation import ranking_key, summarize_drawdown_shortfall
from scenario_overlay import apply_ltv_overlay, refinance_refusal
from simulation_state import (
    SimState, simulate_year_pure,
)
from return_model import ReturnModel, FixedReturn
from objective import ObjectiveFunction, MAX_NET_BENEFIT, objective_cfg
from strategy import AllocationStrategy, StrategyEngine
from strategy import list_strategies
_STRATEGIES = list_strategies()
STRATEGY_BALANCED = _STRATEGIES.get('balanced')


# The space between the loans the search scores before it refines.
_GRID_STEP = 0.05
# The refinement stops once it has the loan within half a point of the home's value.
_REFINED_TO = 0.005


def _load_minimize():
    """Load ``scipy.optimize.minimize_scalar`` lazily; None when scipy is absent.

    scipy is a dev-only dependency (#765/#1080): the ImportError fallback in
    optimize() is a supported mode, not dead code. Issue #1074: this loader is
    the seam that makes BOTH branches deterministically coverable -- tests
    patch _load_minimize instead of setting ``sys.modules['scipy.optimize'] =
    None`` around engine calls. The sys.modules dance is process-global state
    whose finally-restore an interrupted xdist worker can skip, leaving the
    worker poisoned: every later optimize() call silently takes the fallback
    and the coverage gate flaps on the refinement (0 vs 3 uncovered).
    """
    try:
        from scipy.optimize import minimize_scalar
    except ImportError:
        return None
    return minimize_scalar


def _best_loan(scored: Dict[float, dict]) -> float:
    """The loan whose plan ranks first. On a tie, the smallest."""
    return max(sorted(scored), key=lambda ltv: ranking_key(scored[ltv], scored[ltv]['score']))


@dataclass
class ScipyResult(RankedScenario):
    """The best loan a search scored, and what it scored on the way.

    ``refinances_scored`` counts the loans above the current one that have a
    score, and ``refusals`` holds the ones the engine refused, with its reason.
    ``refinanced`` is False when the current loan scored best. ``highest_ltv`` is
    the largest refinance the household may have, given its other debts.
    """
    optimal_params: Dict[str, float] = field(default_factory=dict)
    convergence: bool = False
    n_evaluations: int = 0
    refinanced: bool = False
    highest_ltv: float = 0.0
    refinances_scored: int = 0
    refusals: List[Tuple[float, str]] = field(default_factory=list)


class ScipyOptimizer(Optimizer):
    """Search for the loan-to-value that scores best.

    DP#26: every point is one fold of simulate_year_pure, under a deterministic
    return, so the same household always gets the same answer.
    """

    def __init__(self, base_config: SimulationConfig,
                 return_model: ReturnModel = None,
                 rate_path=None,
                 optimize_vars: List[str] = None):
        super().__init__(base_config, return_model or FixedReturn(base_config.investment_return), rate_path)
        self.optimize_vars = ['ltv'] if optimize_vars is None else optimize_vars
        if self.optimize_vars != ['ltv']:
            raise ValueError(
                f"ScipyOptimizer cannot search {self.optimize_vars}: it varies the "
                f"loan-to-value ('ltv') and nothing else, so a score would not "
                f"depend on any other variable.")

    def optimize(self, strategies: List[AllocationStrategy] = None,
                 objective: ObjectiveFunction = None,
                 use_readvanceable: bool = False,
                 deduct_later: bool = False,
                 refinance_amortization_years: Optional[int] = None) -> List[RankedScenario]:
        """Find the loan-to-value whose plan ranks first under ``objective``.

        Args:
            strategies: Strategy for allocation (usually one)
            objective: Objective function
            use_readvanceable: Whether SM is active
            deduct_later: Whether deduct-later is active
            refinance_amortization_years: issue #655 -- amortization of the new
                loan. Falls back to ``base_config.refinance_amortization_years``;
                with neither declared, every refinance is refused (DP#32) rather
                than silently re-amortized over the incumbent mortgage's
                remaining term.

        Returns:
            List with one ScipyResult. On equal scores the smaller loan wins, so
            a refinance that changes nothing is not recommended.

        A loan the engine does not allow is skipped and reported in
        ``refusals``. Any other error stops the search.
        """
        objective = objective or MAX_NET_BENEFIT
        strategy = (strategies[0] if strategies else STRATEGY_BALANCED)
        current, refinances = self._loans_to_score()
        scored: Dict[float, dict] = {}
        refusals: Dict[float, str] = {}

        def score(ltv: float) -> Optional[dict]:
            """What ranks the plan at this loan, or None when it is refused."""
            try:
                # DP#18/#619/#664/#655: the one authoritative overlay, shared
                # with GridOptimizer. The current loan is the base config itself:
                # a ratio rounded back to dollars could book a cent of cash-out.
                config = self.base_config if ltv == current else apply_ltv_overlay(
                    self.base_config, ltv,
                    refinance_amortization_years=refinance_amortization_years)
                # issue #735: an undrawn facility stays undrawn (DP#32). The
                # draw is a dimension GridOptimizer sweeps and this search does not.
                years, _ = self._run_simulation(
                    config, strategy,
                    use_readvanceable=use_readvanceable, deduct_later=deduct_later,
                    lump_sum=0.0 if ltv == current else config.cash_out,
                )
            except Exception as error:
                reason = refinance_refusal(error)
                if reason is None or ltv == current:
                    raise
                refusals[ltv] = reason
                return None
            # Issue #290: score with the cfg of the config this candidate
            # simulated, never an empty dict.
            shortfall = summarize_drawdown_shortfall(years)
            scored[ltv] = {'label': f"loan-to-value of {ltv:.1%}",
                           'score': objective.evaluate(years, objective_cfg(config)),
                           'exhausted': shortfall['exhausted'],
                           'drawdown_shortfall': shortfall}
            return scored[ltv]

        for ltv in [current, *refinances]:
            score(ltv)
        converged = self._refine(score, scored, refusals)

        best = _best_loan(scored)
        return [ScipyResult(
            scenario_name="scipy_opt_ltv",
            score=scored[best]['score'],
            objective_name=objective.name,
            optimal_params={'ltv': best},
            convergence=converged,
            n_evaluations=len(scored) + len(refusals),
            risk_measures=RiskMeasures(),  # Deterministic
            refinanced=best != current,
            highest_ltv=self._highest_ltv(),
            refinances_scored=len(scored) - 1,
            refusals=sorted(refusals.items()),
        )]

    def _highest_ltv(self) -> float:
        """The largest refinance this household may have: other debts on the home
        use part of the same charge (#657)."""
        config = self.base_config
        return highest_refinance_ltv(
            ltv_max=config.ltv_max, house_value=config.house_value,
            drawn=config.heloc_opening_balance,
            secured_credit_limit=(config.credit_facility_limit
                                  if config.credit_facility_secured else 0.0),
            charge_ltv_limit=config.charge_ltv_limit)

    def _loans_to_score(self) -> Tuple[float, List[float]]:
        """The current loan-to-value, and the larger ones to score: each
        multiple of the step, and the household's maximum itself."""
        house_value = self.base_config.house_value
        if house_value <= 0:
            return 0.0, []  # No home to borrow against.
        current = self.base_config.mortgage_balance / house_value
        maximum = self._highest_ltv()
        steps = (n * _GRID_STEP for n in range(1, round(maximum / _GRID_STEP) + 1))
        # A step within rounding of the maximum is the maximum, and one that
        # borrows nothing is the current loan.
        larger = [ltv for ltv in steps if ltv < maximum - 1e-9] + [maximum]
        return current, [ltv for ltv in larger if cash_out_to_reach(
            ltv, house_value=house_value, mortgage=self.base_config.mortgage_balance) > 0]

    @staticmethod
    def _refine(score, scored: Dict[float, dict], refusals: Dict[float, str]) -> bool:
        """Search between the neighbours of the best loan so far. A refused
        neighbour counts: the largest loan allowed lies before it. Every point
        lands in ``scored`` or ``refusals``. Returns whether the search
        converged."""
        minimize_scalar = _load_minimize()
        if minimize_scalar is None:
            return False  # Without scipy the grid alone decides.
        loans = sorted([*scored, *refusals])
        if len(loans) == 1:
            return True  # Nothing lies between one loan and itself.
        best = _best_loan(scored)
        at = loans.index(best)
        runs_out = scored[best]['exhausted']

        def value(plan: dict) -> float:
            """What tells apart the plans ranked like the best one: the unpaid
            spending when even that one runs out of money, and else the score."""
            return -plan['drawdown_shortfall']['total_unmet'] if runs_out else plan['score']

        # A loan that is refused, or whose plan runs out when another's does not,
        # has to come last. An infinite value would leave the parabola through
        # three points undefined.
        worst = min(value(plan) for plan in scored.values())
        last = worst - abs(worst) - 1

        def negated(ltv):
            plan = score(float(ltv))
            if plan is None or plan['exhausted'] and not runs_out:
                return -last
            return -value(plan)

        found = minimize_scalar(
            negated, bounds=(loans[max(at - 1, 0)], loans[min(at + 1, len(loans) - 1)]),
            method='bounded', options={'xatol': _REFINED_TO})
        return bool(found.success)
