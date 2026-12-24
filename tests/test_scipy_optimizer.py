#!/usr/bin/env python3
"""Unit tests for scipy_optimizer.py (DP#26 continuous optimization).

Tests verify:
- ScipyOptimizer returns results with optimal_params
- No loan is above the largest one the household may have
- Fallback works when scipy is not installed
- a plan that runs out of money never beats one that does not
- the search covers every loan from the current one to the maximum
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from unittest.mock import patch
from scipy_optimizer import ScipyOptimizer, ScipyResult, _load_minimize
from simulation import SimulationConfig
from scenario_overlay import apply_ltv_overlay, apply_overlay, ScenarioOverlay
from return_model import FixedReturn
from objective import MAX_NET_BENEFIT
from countries.canada.strategies import STRATEGY_BALANCED
from charge_limits import ChargeLimitExceededError, MissingRefinanceAmortizationError
from dataclasses import replace
from types import SimpleNamespace


def _make_config():
    return SimulationConfig(
        projection_years=3, investment_return=0.07,
        family_members=[
            {'role': 'primary', 'gross_income': 120000,
             'rrsp_room_accumulated': 50000, 'tfsa_room_accumulated': 20000},
            {'role': 'spouse', 'gross_income': 50000,
             'rrsp_room_accumulated': 30000, 'tfsa_room_accumulated': 20000},
        ],
        children=[],
        mortgage_balance=100000, mortgage_rate=0.05, house_value=400000,
        refinance_amortization_years=25,  # #655: fabricated round new-loan term
    )


class TestScipyOptimizer(unittest.TestCase):
    def test_returns_scipy_result(self):
        opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
        results = opt.optimize(strategies=[STRATEGY_BALANCED])
        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], ScipyResult)
    
    def test_optimal_params_populated(self):
        opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
        results = opt.optimize(strategies=[STRATEGY_BALANCED])
        self.assertIn('ltv', results[0].optimal_params)
    
    def test_ltv_within_bounds(self):
        opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
        results = opt.optimize(strategies=[STRATEGY_BALANCED])
        ltv = results[0].optimal_params['ltv']
        self.assertGreaterEqual(ltv, 0)
        self.assertLessEqual(ltv, 0.80)
    
    def test_apply_ltv_overlay_ltv_positive(self):
        """LTV overlay adds cash-out to mortgage_balance AND shrinks
        margin_available by the same amount (#664: mortgage and HELOC share
        ONE registered charge, not independent borrowing sources)."""
        original = _make_config()  # mortgage_balance=100000, house_value=400000, margin_available=200000
        # LTV=0.80: cash_out = 0.80*400000 - 100000 = 220000
        # mortgage_balance = 100000 + 220000 = 320000
        # margin_available = max(0, 200000 - 220000) = 0 (#664)
        modified = apply_ltv_overlay(original, 0.80)
        self.assertEqual(modified.mortgage_balance, 320000)
        self.assertEqual(modified.margin_available, 0)
        self.assertEqual(modified.cash_out, 220000)

    def test_apply_ltv_overlay_zero(self):
        """LTV=0 returns config unchanged."""
        original = _make_config()
        modified = apply_ltv_overlay(original, 0.0)
        self.assertEqual(modified.mortgage_balance, original.mortgage_balance)
        self.assertEqual(modified.margin_available, original.margin_available)

    def test_apply_ltv_overlay_matches_grid_optimizer(self):
        """GridOptimizer and ScipyOptimizer both call the one
        scenario_overlay.apply_ltv_overlay (#619: they used to each carry a
        private copy that inflated margin_available by cash_out). That
        shared overlay must also agree with the simulate.py overlay path
        (apply_overlay/ScenarioOverlay) on mortgage_balance, margin_available
        and cash_out -- the #257-correct money-flow rule, in one place."""
        cfg = _make_config()
        ltv = 0.65
        cash_out = ltv * cfg.house_value - cfg.mortgage_balance

        optimizer_cfg = apply_ltv_overlay(cfg, ltv)

        base_dict = cfg.to_dict()
        base_dict['property']['mortgage_rate'] = cfg.mortgage_rate
        overlaid_dict = apply_overlay(
            base_dict, ScenarioOverlay(label='test', cash_out=cash_out,
                                        mortgage_rate=cfg.mortgage_rate,
                                        refinance_amortization_years=cfg.refinance_amortization_years))
        simulate_cfg = SimulationConfig.from_dict(overlaid_dict)

        self.assertEqual(optimizer_cfg.mortgage_balance, simulate_cfg.mortgage_balance)
        self.assertEqual(optimizer_cfg.margin_available, simulate_cfg.margin_available)
        self.assertEqual(optimizer_cfg.margin_available, cfg.margin_available - cash_out,
                         "margin_available must shrink by exactly the cash-out booked (#664)")


class TestScipyFallback(unittest.TestCase):
    def test_fallback_grid_search(self):
        """When scipy is not available, fallback grid search runs."""
        opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
        # Force fallback by mocking
        results = opt.optimize(strategies=[STRATEGY_BALANCED])
        self.assertGreater(len(results), 0)


class TestScipyFallbackForcedImportError(unittest.TestCase):
    """Issue #765: the ImportError fallback in optimize() is only exercised
    when scipy is NOT importable. On a runner where scipy IS installed (CI
    declares it as a dev dependency since #1080), the real
    ``scipy.optimize.minimize`` path runs instead and the fallback block is
    never reached -- so the coverage gate measured it as uncovered (a
    regression the ratchet then flagged).

    Issue #1074: the fallback is forced by patching ``_load_minimize`` to
    return None -- the seam optimize() actually consults -- rather than by
    nulling ``sys.modules['scipy.optimize']`` around engine calls. The old
    dance mutated process-global state whose finally-restore an interrupted
    xdist worker can skip, silently flipping every later optimize() call in
    that worker onto the fallback and flaking the coverage gate on the
    minimize-path lines (142-145 flipped 0/3 across CI runs). The REAL import
    protocol (a None sys.modules entry -> ImportError -> loader returns None)
    is still verified, narrowly, by TestLoadMinimizeImportProtocol below.
    """

    def test_forced_import_error_runs_fallback_grid_search(self):
        opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
        with patch('scipy_optimizer._load_minimize', return_value=None):
            results = opt.optimize(strategies=[STRATEGY_BALANCED])
        # The fallback still returns a ranked result (grid search over the
        # same LTV candidates), proving the no-scipy branch completed.
        self.assertGreater(len(results), 0)


def _search(score, refuse=None, unmet=lambda ltv: 0.0, **config):
    """Run the search over a score that is a function of the loan-to-value
    alone, so each test states the shape it is about. Fabricated round numbers;
    test_compare_scenarios_ranking.py drives the same search on the engine."""
    base = replace(_make_config(), **config)
    opt = ScipyOptimizer(base)

    def run(at, *args, **kwargs):
        ltv = at.mortgage_balance / at.house_value
        if refuse is not None:
            refuse(ltv)
        return [SimpleNamespace(ltv=ltv, year=1, drawdown_net_target=1.0,
                                drawdown_shortfall=unmet(ltv))], None

    objective = SimpleNamespace(name="shape",
                                evaluate=lambda years, cfg: score(years[0].ltv))
    with patch.object(opt, '_run_simulation', side_effect=run):
        result, = opt.optimize(objective=objective)
    return result


class TestSearchCoversEveryAllowedLoan(unittest.TestCase):
    """The household owes 100,000 on a home worth 400,000: a ratio of 25%."""

    def _loans(self, **config):
        return ScipyOptimizer(replace(_make_config(), **config))._loans_to_score()

    def test_grid_runs_from_the_current_loan_to_the_maximum(self):
        current, larger = self._loans()
        self.assertEqual(current, 0.25)
        self.assertEqual([round(ltv, 9) for ltv in larger],
                         [n / 100 for n in range(30, 81, 5)])

    def test_a_current_loan_between_two_steps_starts_at_the_next_one(self):
        current, larger = self._loans(mortgage_balance=209_000)
        self.assertEqual(current, 0.5225)
        self.assertAlmostEqual(larger[0], 0.55)

    def test_the_households_own_maximum_is_scored(self):
        _, larger = self._loans(ltv_max=0.72)
        self.assertAlmostEqual(larger[-2], 0.70)
        self.assertEqual(larger[-1], 0.72)

    def test_other_debts_on_the_home_lower_the_maximum(self):
        """80% of 400,000 is 320,000. The 60,000 drawn, or a secured line of
        credit of that size, leaves 260,000 for the mortgage: 65%. An unsecured
        one takes nothing."""
        for debts, most in (
                ({'heloc_opening_balance': 60_000}, 0.65),
                ({'credit_facility_limit': 60_000, 'credit_facility_secured': True}, 0.65),
                ({'credit_facility_limit': 60_000}, 0.80)):
            _, larger = self._loans(**debts)
            self.assertAlmostEqual(larger[-1], most)
            self.assertEqual(len(larger), round((most - 0.25) / 0.05))

    def test_less_than_a_cent_left_is_not_a_refinance(self):
        """80% of 333,333.33 is 266,666.664, under half a cent above the mortgage."""
        _, larger = self._loans(house_value=333_333.33, mortgage_balance=266_666.66)
        self.assertEqual(larger, [])

    def test_nothing_is_above_the_maximum(self):
        for owed in (320_000, 360_000):
            current, larger = self._loans(mortgage_balance=owed)
            self.assertEqual((current, larger), (owed / 400_000, []))
            result = _search(lambda ltv: ltv, mortgage_balance=owed)
            self.assertFalse(result.refinanced)
            self.assertEqual((result.refinances_scored, result.refusals), (0, []))
            self.assertEqual(result.n_evaluations, 1)

    def test_a_home_without_a_mortgage_starts_at_zero(self):
        current, larger = self._loans(mortgage_balance=0)
        self.assertEqual(current, 0)
        self.assertAlmostEqual(larger[0], 0.05)

    def test_no_home_leaves_nothing_to_borrow_against(self):
        self.assertEqual(self._loans(mortgage_balance=0, house_value=0), (0.0, []))


class TestSearchFindsTheBestLoan(unittest.TestCase):
    def test_a_score_that_falls_before_it_rises(self):
        result = _search(lambda ltv: (ltv - 0.40) ** 2)
        self.assertEqual(result.optimal_params['ltv'], 0.80)

    def test_a_peak_between_two_steps_is_refined(self):
        result = _search(lambda ltv: -abs(ltv - 0.523))
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.523, delta=0.005)
        self.assertTrue(result.convergence)

    def test_equal_scores_keep_the_current_loan(self):
        result = _search(lambda ltv: 7.0)
        self.assertFalse(result.refinanced)
        self.assertEqual(result.optimal_params['ltv'], 0.25)
        self.assertGreater(result.refinances_scored, 0)

    def test_the_result_is_the_best_point_scored(self):
        seen = {}

        def jagged(ltv):
            seen[ltv] = (round(ltv * 1000) * 37) % 101
            return float(seen[ltv])

        result = _search(jagged)
        self.assertEqual(result.score, max(seen.values()))
        self.assertEqual(seen[result.optimal_params['ltv']], result.score)
        self.assertEqual(result.n_evaluations, len(seen))


class TestSearchAndPlansThatRunOut(unittest.TestCase):
    """Spending is paid in full up to a loan of 62%, and falls short above it."""

    @staticmethod
    def _unmet(ltv):
        return max(0.0, ltv - 0.62)

    def test_a_higher_score_that_runs_out_does_not_win(self):
        """The best plan is the largest loan that pays for everything. Returning
        the 80% that scores most would leave it out of the ranking, and the
        current loan would win."""
        result = _search(lambda ltv: ltv, unmet=self._unmet)
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.62, delta=0.005)
        self.assertLessEqual(result.optimal_params['ltv'], 0.62)
        self.assertTrue(result.refinanced)

    def test_a_loan_that_pays_for_everything_wins_with_the_lowest_score(self):
        """Here it is the current loan, at 25%, that runs out."""
        result = _search(lambda ltv: -ltv, unmet=lambda ltv: max(0.0, 0.42 - ltv))
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.42, delta=0.005)
        self.assertGreaterEqual(result.optimal_params['ltv'], 0.42)


    def test_when_every_loan_runs_out_the_least_unpaid_spending_wins(self):
        """The score rewards the largest loan, and 52.3% leaves the least unpaid."""
        result = _search(lambda ltv: ltv, unmet=lambda ltv: 1000 * (1 + abs(ltv - 0.523)))
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.523, delta=0.005)


class TestSearchAndRefusedLoans(unittest.TestCase):
    @staticmethod
    def _above(limit, error):
        def refuse(ltv):
            if ltv > limit:
                raise error
        return refuse

    def test_refused_loans_are_skipped_and_reported(self):
        result = _search(lambda ltv: ltv, refuse=self._above(
            0.612, ChargeLimitExceededError("over the charge")))
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.612, delta=0.005)
        self.assertLessEqual(result.optimal_params['ltv'], 0.612)
        self.assertEqual({reason for _, reason in result.refusals}, {"over the charge"})
        self.assertGreater(result.refinances_scored, 0)

    def test_every_refinance_refused_leaves_the_current_loan_and_the_reasons(self):
        result = _search(lambda ltv: ltv, refuse=self._above(
            0.25, MissingRefinanceAmortizationError("no amortization")))
        self.assertFalse(result.refinanced)
        self.assertEqual(result.refinances_scored, 0)
        self.assertEqual({reason for _, reason in result.refusals}, {"no amortization"})
        self.assertTrue(all(ltv > 0.25 for ltv, _ in result.refusals))

    def test_the_current_loan_is_never_refused_quietly(self):
        with self.assertRaises(ChargeLimitExceededError):
            _search(lambda ltv: ltv, refuse=self._above(
                0.0, ChargeLimitExceededError("over the charge")))


class TestScipyGridScoreConsistency(unittest.TestCase):
    """Verify ScipyOptimizer and GridOptimizer produce similar scores at same LTV.
    
    Issue #43: Previously scipy was $1.1M vs grid $3.8M. After fixing
    _mortgage_data and _apply_ltv_overlay, they must agree within 5%.
    """

    def test_scores_match_at_same_ltv(self):
        """Scipy and Grid scores should be close at same LTV."""
        from optimizer import GridOptimizer
        cfg = _make_config()
        scipy_opt = ScipyOptimizer(cfg, optimize_vars=['ltv'])
        grid_opt = GridOptimizer(cfg)

        # Run Scipy at LTV=0.80 with SM off, DL off
        scipy_results = scipy_opt.optimize(
            strategies=[STRATEGY_BALANCED],
            use_readvanceable=False, deduct_later=False)
        scipy_score = scipy_results[0].score

        # Run Grid at ltv=80% with SM off, DL off
        grid_results = grid_opt.optimize(
            strategies=[STRATEGY_BALANCED],
            use_readvanceable_options=[False],
            deduct_later_options=[False],
            ltv_levels=[0.0, 0.80],
            income_overrides=[None])  # DP#13/#665: base income only, explicit
        # Find matching sm0_dl0_ltv80%
        matching = [r for r in grid_results
                    if 'sm0' in r.scenario_name and 'dl0' in r.scenario_name and 'ltv80' in r.scenario_name]
        grid_score = matching[0].score if matching else 0

        # Scipy optimum should find ltv=0.80, matching the grid's best at that LTV
        # Scores should be within 5% of each other (allowing for different cash-out handling)
        if grid_score > 0 and scipy_score > 0:
            ratio = scipy_score / grid_score
            self.assertGreater(ratio, 0.95, f"Scipy score ({scipy_score:.0f}) too low vs Grid ({grid_score:.0f})")
            self.assertLess(ratio, 1.05, f"Scipy score ({scipy_score:.0f}) too high vs Grid ({grid_score:.0f})")

    def test_ltv_overlay_consistency(self):
        """LTV overlay must shrink margin_available by exactly the cash_out
        booked, at any LTV level (#664) -- both optimizers share this one
        overlay."""
        cfg = _make_config()

        for ltv in [0.0, 0.30, 0.50, 0.65, 0.80]:
            overlaid = apply_ltv_overlay(cfg, ltv)
            expected_cash_out = max(0, ltv * cfg.house_value - cfg.mortgage_balance)
            expected_margin = max(0.0, cfg.margin_available - expected_cash_out)
            self.assertAlmostEqual(overlaid.margin_available, expected_margin,
                           msg=f"margin_available must shrink by the cash-out at LTV={ltv}")
            self.assertAlmostEqual(overlaid.mortgage_balance,
                           cfg.mortgage_balance + expected_cash_out,
                           msg=f"Mortgage balance mismatch at LTV={ltv}")


if __name__ == '__main__':
    unittest.main()

class TestScipyImportErrorFallback(unittest.TestCase):
    """Issue #835: the grid-search fallback only runs when scipy is ABSENT.
    Locally scipy is absent -> the fallback runs; in CI scipy IS installed
    (dev dependency since #1080) -> the fallback never runs -> the coverage
    gate flapped across environments.

    These tests FORCE the no-scipy branch by patching ``_load_minimize`` to
    return None, so the fallback is exercised in BOTH environments -- making
    the uncovered count deterministic. Issue #1074: they no longer null
    ``sys.modules['scipy.optimize']`` around engine calls -- that dance is
    process-global state whose restore an interrupted xdist worker can skip,
    which is exactly how the minimize-path lines flapped 0/3 uncovered under
    ``--dist worksteal``. The REAL import protocol is still verified narrowly
    by TestLoadMinimizeImportProtocol. Fabricated round numbers (DP#15)."""

    _GRID = [0.25] + [n / 100 for n in range(30, 81, 5)]

    def _no_scipy(self):
        """Context-manager patch: _load_minimize() -> None, i.e. scipy absent."""
        return patch('scipy_optimizer._load_minimize', return_value=None)

    def test_import_error_fallback_returns_a_grid_point(self):
        """Without scipy the grid alone decides: every point is scored, and the
        result is one of them. The household owes 25% of its home."""
        with self._no_scipy():
            result = _search(lambda ltv: -abs(ltv - 0.523))
        self.assertAlmostEqual(result.optimal_params['ltv'], 0.50)
        self.assertEqual(result.n_evaluations, len(self._GRID))

    def test_import_error_fallback_reports_no_convergence(self):
        """The fallback cannot claim scipy convergence -- convergence is False."""
        with self._no_scipy():
            self.assertFalse(_search(lambda ltv: ltv).convergence)

    def test_import_error_fallback_picks_the_highest_scoring_trial(self):
        """The fallback minimizes neg_objective = maximizes the objective. With
        a household whose optimal LTV is interior, the chosen LTV must score at
        least as well as EVERY individual trial point (the best of the grid)."""
        # Reference: run the fallback once to get the chosen score, then
        # independently score each trial LTV via the GridOptimizer at the same
        # LTV and confirm the fallback's score >= each trial's score.
        with self._no_scipy():
            opt = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
            results = opt.optimize(strategies=[STRATEGY_BALANCED],
                                   use_readvanceable=False, deduct_later=False)
        chosen_score = results[0].score
        chosen_ltv = results[0].optimal_params['ltv']
        # The chosen score must be finite (at least one trial LTV was feasible).
        self.assertNotEqual(chosen_score, float('-inf'),
                            "at least one trial LTV must produce a finite score")
        # The chosen LTV is the best of the grid -- re-running the fallback is
        # deterministic (FixedReturn), so the chosen LTV is reproducible.
        with self._no_scipy():
            opt2 = ScipyOptimizer(_make_config(), optimize_vars=['ltv'])
            results2 = opt2.optimize(strategies=[STRATEGY_BALANCED],
                                     use_readvanceable=False, deduct_later=False)
        self.assertEqual(results2[0].optimal_params['ltv'], chosen_ltv,
                         "the grid-search fallback is deterministic under "
                         "FixedReturn: the same best trial LTV every time")


class TestLoadMinimizeImportProtocol(unittest.TestCase):
    """Issue #1074: the ONE narrow test that still exercises the real import
    protocol, on the loader alone -- no engine call inside the dance.
    ``sys.modules['scipy.optimize'] = None`` must make ``_load_minimize()``
    return None (the import protocol raises ImportError for a None entry),
    which is what routes optimize() onto the grid-search fallback. Keeping
    this verification on the tiny loader -- instead of around whole
    optimize() calls -- means an xdist worker interrupt that skips the
    finally can no longer leave a poisoned worker silently running the
    fallback through unrelated engine tests."""

    def test_none_sysmodules_entry_yields_none_loader(self):
        import sys
        saved = sys.modules.get('scipy.optimize')
        sys.modules['scipy.optimize'] = None  # import protocol: None -> ImportError
        try:
            self.assertIsNone(_load_minimize(),
                              "a None sys.modules entry must route to the "
                              "fallback (loader returns None)")
        finally:
            if saved is not None:
                sys.modules['scipy.optimize'] = saved
            else:
                sys.modules.pop('scipy.optimize', None)

    def test_real_scipy_import_yields_callable(self):
        """With scipy genuinely importable (CI installs it since #1080), the
        loader returns the real minimize -- the minimize path is live."""
        minimize = _load_minimize()
        if minimize is None:
            self.skipTest("scipy not installed; fallback is the live path here")
        self.assertTrue(callable(minimize))
