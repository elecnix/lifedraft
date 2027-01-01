#!/usr/bin/env python3
"""
Mortgage Refinance + Smith Manoeuvre Strategy Optimizer

Thin CLI that delegates to modular engines:
  - countries/canada/strategies.py: discover_strategies() for strategy enumeration (DP#6)
  - simulation.py: FamilySimulation for year-by-year projection (DP#3, DP#8)
  - rate_model.py: build_rate_path for mortgage rate paths

NOTE: The old evaluate_strategy() and generate_strategies() have been
removed. Use evaluate_strategy_with_simulation() and discover_strategies()
from strategy.py instead.
"""

import contract_schema
from tax_data import default_tax_provider
import json
import argparse
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional

from tax_calculator import (
    marginal_rate,
)
from strategy import (
    AllocationStrategy, StrategyEngine, FamilyState, AllocationResult,
    create_strategy_from_config,
)
from countries.canada.strategies import STRATEGIES, discover_strategies
from simulation import FamilySimulation
from charge_limits import (ChargeLimitExceededError, MissingRefinanceAmortizationError,
                           cash_out_to_reach, format_ltv)
from config_access import (
    set_return_rate,
    resolve_return_rate,
    has_readvanceable_facility,
    resolve_heloc_rate,
)
from scenario_overlay import (ScenarioOverlay, build_overlay_config, max_refinance_ltv,
                              refinance_amortization_fallback)
from simulation_config import SimulationConfig
from year_result import YearResult
from member_config import find_member_by_role  # DP#25 (#998): data-layer helper
# DP#25 (#998): inject the simulation-layer callables scenario_discovery needs
# (marginal_rate, strategy types/engine, rate resolvers) so the scenario layer
# has ZERO runtime imports from tax_calculator / strategy / simulation_config.
# Importing simulation_deps configures the injection point at import time.
import simulation_deps  # noqa: F401  (import side-effect: configures scenario_discovery)
from countries.canada.rate_model import (
    RatePath, build_rate_path,
)
# Issue #232 slice 5: compute_min_extraction / print_cashout_report are the ONLY
# static production edges into countries.canada.cashout_optimizer. The reach
# guard (tests/architecture/test_unreached_rule_modules.py) follows CALLS from
# the production entry points, and a jurisdiction_providers registry lookup is
# invisible to it -- routing these through the seam would orphan the module and
# fire the guard. It is not on KNOWN_UNREACHED (and must not be added), so the
# direct import and call stay.
from countries.canada.cashout_optimizer import compute_min_extraction, print_cashout_report
# Issue #732 (DP#25): objective.py resolves the estate math through the
# jurisdiction provider seam and cannot import countries.canada.estate. A
# runtime registry lookup is invisible to the static call graph, so the
# production reach edge to countries.canada.estate.compute_estate must be a real
# CALL in a reached module; optimize.py is that reached module and calls
# compute_estate directly via the shared arg-prep helper objective._estate_call_args
# (one source for the terminal-YearResult -> compute_estate mapping, no restated
# logic).
#
# The guard that ENFORCES this is not test_unreached_rule_modules.py -- that one
# only asks that SOME public entry point of countries.canada.estate be reached,
# which rules_disposition._disposition_gain_tax already satisfies by calling
# tax_on_capital_gain_at_death (deleting this import alone leaves it 6/6 green).
# The enforcing test is
# tests/test_jurisdiction_agnostic.py::TestObjectiveNoCanadaImports::
# test_estate_is_statically_reached_from_production, which pins compute_estate
# by name and fails the moment this call moves behind the seam.
from countries.canada.estate import compute_estate
from objective import (
    ObjectiveFunction, MAX_NET_BENEFIT,
    compute_net_benefit,
    objective_cfg,
    estate_is_declared, _estate_call_args,
    OBJECTIVES, get_objective,
)
from liquidation_waterfall import summarize_solvency
from runway import (
    RunwayCurvePoint, absent_runway, shift_income_scenario_dates,
)
from decumulation import (
    summarize_drawdown_shortfall, worst_drawdown_shortfall, ranking_key,
)
import model_fidelity
from datetime import date as _date

import os
import collections

import process_pool


# ── Scenario-sweep parallelism (perf) ────────────────────────────────────────
# The optimizer evaluates each SCENARIO -- one ``run_optimization`` over a
# (refinance option x mortgage structure x income scenario) cell -- as an
# INDEPENDENT pure fold (DP#26: ``simulate_year_pure`` reads nothing off
# ``self``), so the outer sweeps that loop ``run_optimization`` are
# embarrassingly parallel. Each whole ``run_optimization`` scenario is
# dispatched through ``process_pool.map_ordered`` -- the ONE pool helper, shared
# with voi.py (#292) -- which collects the results IN INPUT ORDER, so the
# subsequent deterministic sort produces byte-identical output to the serial
# version regardless of which worker finished first. Returns are deterministic
# (``FixedReturn``), so every scenario's fold is reproducible in any worker;
# parallelism never changes a scenario's math. A scenario runs its own (small)
# strategy loop SERIALLY inside its worker, so there is never a nested pool.
#
# Workers use the ``forkserver`` start method (``process_pool.START_METHOD``),
# never an implicit ``fork``: a worker re-imports this module rather than
# inheriting the parent's memory. Every payload carries a ``label`` naming its
# scenario, so a task that exceeds ``OPTIMIZE_TASK_TIMEOUT`` seconds (default
# 3600) fails loudly with ``process_pool.PoolStallError`` naming it, instead of
# hanging the run.
#
# Worker count resolution (highest priority first):
#   1. an explicit ``set_workers(n)`` call (the CLI ``--workers`` flag);
#   2. the ``OPTIMIZE_WORKERS`` environment variable;
#   3. the CPUs THIS process may use (``process_pool.available_cpus()``: the
#      affinity mask, not the machine) minus one; serial when undeterminable.
# Each run sizes its own pool, with no knowledge of other runs: when several
# optimize.py / voi.py jobs run at once, set ``OPTIMIZE_WORKERS`` / ``--workers``
# so that runs x workers stays within the available CPUs (README).
# A resolved count of ``1`` (or a single-scenario sweep) takes the SERIAL path
# — no pool, no pickling — so ``--workers 1`` is provably identical to the
# pre-parallel code path.
_WORKERS: Optional[int] = None

# Sentinel wrapping a scenario that ``run_optimization`` REFUSED with one of the
# two typed, EXPECTED infeasibilities (over the shared charge; a cash-out with
# no declared re-amortization term). The serial LTV sweep caught these
# per-candidate and recorded a refusal marker instead of aborting; carrying the
# reason back across the pool boundary preserves that exact behaviour.
_ScenarioRefused = collections.namedtuple('_ScenarioRefused', ['reason'])


# ── Risk-objective stochastic ensemble (issue #937) ──────────────────────────
# A distributional (risk) objective -- one whose ``rank_from_distribution`` is
# set, e.g. ``max_cvar_terminal`` / ``max_p10_terminal`` -- ranks a candidate by
# a tail statistic of its terminal-wealth distribution, so it needs a
# DISTRIBUTION, not the single deterministic path the main sweep evaluates. When
# such an objective is selected AND the household declared a stochastic return
# model, ``evaluate_strategy_with_simulation`` re-runs the candidate over
# ``RISK_ENSEMBLE_PATHS`` re-seeded return paths and ranks by the aggregate. A
# per-path objective (the default, and every deterministic household including
# the golden fixture) never enters this branch -> byte-identical to before.
# Seeds are ``RISK_ENSEMBLE_SEED_BASE + i`` (DP#23: reproducible). The path count
# is read from the environment at import so every pool worker agrees on it.
RISK_ENSEMBLE_SEED_BASE = 42
_DEFAULT_RISK_ENSEMBLE_PATHS = 200


def _risk_paths_from_env(env_val: Optional[str]) -> int:
    """Resolve the ensemble path count from ``RISK_ENSEMBLE_PATHS`` (an unset or
    blank value -> the default; any set value is floored at 1)."""
    if env_val is not None and env_val.strip() != '':
        return max(1, int(env_val))
    return _DEFAULT_RISK_ENSEMBLE_PATHS


RISK_ENSEMBLE_PATHS = _risk_paths_from_env(os.environ.get('RISK_ENSEMBLE_PATHS'))


def _resolve_workers() -> int:
    """The effective worker count, resolved once and cached.

    An explicit ``set_workers`` wins; else ``OPTIMIZE_WORKERS``; else the CPUs
    this process may use minus one. Always at least 1 (serial)."""
    global _WORKERS
    if _WORKERS is None:
        env = os.environ.get('OPTIMIZE_WORKERS')
        if env is not None and env.strip() != '':
            _WORKERS = max(1, int(env))
        else:
            # DP#32 (#292): the count honours the affinity mask (taskset, a
            # container's cpuset), not the machine's core count. An
            # undeterminable count is an explicit None-check -> serial, never
            # `... or N`, which would invent a width nobody measured.
            cpus = process_pool.available_cpus()
            _WORKERS = 1 if cpus is None else max(1, cpus - 1)
    return _WORKERS


def set_workers(n: int) -> None:
    """Override the scenario-sweep worker count (CLI ``--workers``).

    ``n <= 1`` forces the serial path. Changing the count shuts the live pool
    down, so its idle workers do not linger at the old width (the next parallel
    sweep builds one at the new width; ``process_pool.get_pool`` never lets two
    pools coexist either way)."""
    global _WORKERS
    resolved = max(1, int(n))
    if resolved != _WORKERS:
        process_pool.shutdown_pool()
    _WORKERS = resolved


def _run_scenario_task(payload: Dict):
    """Worker entry point: run ONE scenario's ``run_optimization`` fold.

    A module-level function (picklable) that unpacks the scenario's
    ``run_optimization`` keyword arguments and returns its ranked results.
    ``catch_refusals`` mirrors the serial LTV sweep's narrow per-candidate
    catch: the two typed, EXPECTED infeasibilities become a ``_ScenarioRefused``
    the parent records as a refusal marker; ANY other exception propagates (a
    bug must fail loud, #657). No scenario math is duplicated or altered here."""
    kwargs = payload['kwargs']
    if payload.get('catch_refusals'):
        try:
            return run_optimization(**kwargs)
        except (ChargeLimitExceededError, MissingRefinanceAmortizationError) as exc:
            return _ScenarioRefused(f"{type(exc).__name__}: {exc}")
    return run_optimization(**kwargs)


def _map_scenarios(payloads: List[Dict]) -> List:
    """Run a list of scenarios, returning each one's result IN INPUT ORDER.

    Serial (no pool, no pickling) when the resolved worker count is 1, the
    sweep has a single scenario, or we are already inside a worker; otherwise
    dispatched across the persistent pool via ``process_pool.map_ordered``,
    which preserves input order. Order preservation is what lets each caller's
    deterministic sort reproduce the serial ranking exactly (the hard
    requirement: byte-identical ``--json`` output).

    Every payload must carry a ``label`` (a KeyError otherwise, never a
    default): it is how a stalled task is named in ``PoolStallError``."""
    if not payloads:
        return []
    if _resolve_workers() <= 1 or len(payloads) == 1 or process_pool.in_worker():
        return [_run_scenario_task(p) for p in payloads]
    return process_pool.map_ordered(
        _run_scenario_task, payloads, [p['label'] for p in payloads],
        width=_resolve_workers(),
        task_timeout_s=process_pool.task_timeout_from_env(
            os.environ.get('OPTIMIZE_TASK_TIMEOUT')))


class ObjectiveSelectionError(ValueError):
    """A --objective / decisions.objective name that names no registered
    objective. Raised (DP#32) naming the bad value and the valid names, so a
    typo is refused loudly rather than silently scoring the run under the
    default. Issue #862."""


def _list_objectives_text() -> List[str]:
    """The registry rendered for --list-objectives: name + one-line
    description, in registration order. Issue #862 (DP#22): the objectives are
    data; this lists the sockets the plug can go into."""
    lines = []
    for name, obj in OBJECTIVES.items():
        desc = (obj.description or "").split(". ")[0].strip()
        lines.append(f"  {name:<32} {desc}")
    return lines


def resolve_objective(cli_name: Optional[str], cfg: Dict) -> ObjectiveFunction:
    """Resolve the ObjectiveFunction a run is scored under (issue #862, DP#22).

    Resolution order, highest priority first:
      1. the CLI ``--objective <name>`` override (ad-hoc comparison), if given;
      2. the contract's declared ``decisions.objective`` (carried onto the
         internal config as ``cfg['objective']`` by input_contract), if any;
      3. the historical default ``MAX_NET_BENEFIT``.

    The optimizer ranks, it doesn't choose (DP#22); this is the one place the
    choice is read. An unknown name -- from either source -- is refused loudly
    (DP#32) via ``ObjectiveSelectionError``, naming the bad value and listing
    the valid names, never silently falling back to the default. The
    contract-sourced name was already validated at the ingestion boundary
    (input_contract), so the only way step 2 raises is a hand-built internal
    config; validating here too keeps this function honest on its own.
    """
    name = cli_name if cli_name is not None else cfg.get('objective')
    if name is None:
        return MAX_NET_BENEFIT
    try:
        return get_objective(name)
    except (KeyError, ValueError):
        raise ObjectiveSelectionError(
            f"Unknown objective: {name!r}. The optimizer ranks strategies under "
            f"a chosen objective (DP#22); an unknown name is refused rather than "
            f"silently scored under the default (DP#32). "
            f"Valid objectives: {sorted(OBJECTIVES)}."
        )



def _risk_ensemble_scores(
    config: SimulationConfig,
    adapter,
    strategy: AllocationStrategy,
    rate_path: RatePath,
    use_readvanceable: bool,
    deduct_later: bool,
    lump_sum: float,
    free_cash: float,
    objective: ObjectiveFunction,
    cfg_dict: Dict,
    seed: int = RISK_ENSEMBLE_SEED_BASE,
) -> Optional[List[float]]:
    """Per-path terminal scores over a re-seeded stochastic-return ensemble
    (issue #937), or ``None`` when the household declared no stochastic return
    model.

    Only the INVESTMENT return varies across the ensemble -- the mortgage
    ``rate_path`` and every other candidate parameter are held fixed, so the
    spread the risk objective sees is pure sequence-of-returns risk on the
    portfolio. Each member re-seeds the household's OWN declared return model
    (``dataclasses.replace`` re-runs ``ReturnModel.__post_init__`` to regenerate
    that seed's rate path), so the mean/sigma are the household's, never
    invented here (DP#32). Returning ``None`` when the model is not stochastic
    lets the caller keep the single deterministic score -- an absent
    distribution is not a zero distribution.

    DP#23: ``seed`` threads the reproducible RNG base to the caller. The default
    (``RISK_ENSEMBLE_SEED_BASE = 42``) preserves the historical behaviour
    byte-for-byte; ``seed=0`` is a valid, falsy seed and is honoured as-is.
    """
    from dataclasses import replace
    from return_model import ReturnModel

    data = config.return_model_data
    if not data:
        return None
    base = ReturnModel.from_dict(data)
    if base.type not in ('stochastic', 'mean_reverting'):
        return None

    scores: List[float] = []
    for i in range(RISK_ENSEMBLE_PATHS):
        rm = replace(base, seed=seed + i)
        sim = FamilySimulation(
            config=config,
            adapter=adapter,
            strategy=strategy,
            rate_path=rate_path,
            use_readvanceable=use_readvanceable,
            deduct_later=deduct_later,
            lump_sum=lump_sum,
            free_cash=free_cash,
            return_model=rm,
        )
        scores.append(objective.evaluate(sim.run(), cfg_dict))
    return scores


def evaluate_strategy_with_simulation(
    name: str,
    strategy: AllocationStrategy,
    config: SimulationConfig,
    rate_path: RatePath,
    use_readvanceable: bool = True,
    deduct_later: bool = False,
    lump_sum: float = 0.0,
    free_cash: float = 0.0,
    objective: ObjectiveFunction = None,
    include_year_by_year: bool = True,
) -> Dict:
    """Evaluate a strategy using the modular simulation engine.

    This replaces the old monolithic evaluate_strategy().
    The caller provides a pre-built SimulationConfig and RatePath,
    keeping this function pure and composable.

    Args:
        objective: ObjectiveFunction for scoring (default: MAX_NET_BENEFIT).
                   Per DP#22, the optimizer ranks, it doesn't choose.

    The returned dict always carries ``year_by_year`` — the serialized per-year
    series (issue #248), which the JSONL session logger (issue #239) persists
    alongside the summary so successive runs can be compared.

    When ``include_year_by_year`` is False (issue #1058), the per-year
    serialization is skipped and ``year_by_year`` is an empty list.  This is
    the opt-in fast path for score-only callers (VOI sweep) that never read
    the series.  DP#13: the default (True) preserves existing behaviour;
    the flag is an explicit opt-in, never a silent fallback.
    """
    # DP#22: default to MAX_NET_BENEFIT for backward compatibility
    if objective is None:
        objective = MAX_NET_BENEFIT
    # DP#8: Create a jurisdiction adapter for FamilySimulation
    from countries.canada.adapter import CanadaAdapter
    adapter = CanadaAdapter(config)

    sim = FamilySimulation(
        config=config,
        adapter=adapter,
        strategy=strategy,
        rate_path=rate_path,
        use_readvanceable=use_readvanceable,
        deduct_later=deduct_later,
        lump_sum=lump_sum,
        free_cash=free_cash,
    )
    results = sim.run()

    # Build config dict for the objective (issue #290, DP#9): ONE spelling,
    # objective.objective_cfg, shared with the optimizer framework modes.
    cfg_dict = objective_cfg(config)

    # D11 (#1072): compute the estate ONCE per strategy and reuse it for the
    # objective's SM deemed-disposition tax (compute_net_benefit reads it), the
    # net_benefit report column, and the after_tax_estate report column.
    # compute_estate is expensive on a large SM sleeve; pre-#1072 it ran 2-3x
    # per strategy. Stashed on the per-strategy cfg_dict under a private key.
    # N1: keyed by IDENTITY to the results list (``is``, held by the stash so
    # CPython's list free-list cannot recycle a freed address into a stale
    # match) so the stash cannot leak across different ``results`` --
    # _risk_ensemble_scores calls objective.evaluate for N ensemble paths with
    # the SAME cfg_dict, so an un-keyed stash would price every ensemble path
    # with the representative path's estate (a >$1M silent error on a net_benefit
    # + rank_from_distribution objective).
    _estate_args = _estate_call_args(results, cfg_dict)
    _precomputed_estate = (compute_estate(**_estate_args)
                           if _estate_args is not None else None)
    cfg_dict['_precomputed_estate_result'] = _precomputed_estate
    cfg_dict['_precomputed_estate_for'] = results  # strong ref; is-compared

    net = objective.evaluate(results, cfg_dict)
    # Issue #937: a distributional (risk) objective ranks by a tail statistic of
    # the terminal-wealth DISTRIBUTION, so it scores the candidate over a
    # stochastic-return ensemble rather than by this single representative path.
    # ``results`` above stays the representative trajectory the report shows; the
    # RANKING score becomes the aggregate over the ensemble. Absence-safe: a
    # per-path objective (rank_from_distribution is None) or a household with no
    # stochastic return model keeps ``net`` unchanged -> byte-identical ranking.
    objective_score = net
    if objective.rank_from_distribution is not None:
        _ensemble = _risk_ensemble_scores(
            config, adapter, strategy, rate_path, use_readvanceable,
            deduct_later, lump_sum, free_cash, objective, cfg_dict)
        if _ensemble is not None:
            objective_score = objective.aggregate(_ensemble, cfg_dict)
    brackets = default_tax_provider().get_combined_brackets()

    # Also compute net_benefit for backward-compatible reporting
    net_benefit = compute_net_benefit(results, cfg_dict)

    # Issue #672: #661's VOI sweep measured that the estate election levers
    # (spousal rollover, TFSA successor holder, principal-residence
    # designation, rollover_overrides, life insurance) move
    # max_after_tax_estate by $84,998 on a reference household and moved
    # net_benefit by exactly $0 -- a measurement that predates #1034 and #290,
    # which now price net_benefit's SM sleeve and registered balances through
    # the estate path (the non-reg pot, TFSA, residence and insurance levers
    # remain outside net_benefit).
    # Computed UNCONDITIONALLY here -- not gated on which `objective` argument
    # was passed -- so a household that declared its estate elections can see
    # the figure net_benefit is blind to without a separate CLI invocation.
    # See model_fidelity.py's `net_benefit_omits_estate_elections` caveat,
    # which names this objective wherever net_benefit is the one reported.
    # Issue #732 (DP#25): call compute_estate DIRECTLY here (not via
    # objective.compute_after_tax_estate) so the static reach-detector sees a
    # real production edge optimize -> countries.canada.estate.compute_estate.
    # objective._estate_call_args is the shared pure arg-prep (no countries
    # import in objective.py); the registry-only path objective uses would be
    # invisible to the call graph. The result is identical to
    # compute_after_tax_estate(...).net_estate -- same function, same args.
    # D11 (#1072): reuse the per-strategy EstateResult computed above (the
    # objective and net_benefit column already read it via the cfg stash) --
    # compute_estate now runs exactly ONCE per strategy. The static
    # reach-detector still sees the compute_estate call in the precompute above,
    # so the optimize -> countries.canada.estate production edge is preserved.
    after_tax_estate = (_precomputed_estate.net_estate
                        if _precomputed_estate is not None else 0.0)

    # Cumulative values for reporting
    total_rrsp_savings = sum(yr.rrsp_tax_savings for yr in results)
    total_sm_savings = sum(yr.readvance_tax_savings for yr in results)

    final = results[-1]

    # DP#8/DP#25: thread the per-year series through to the reporting layer.
    # The reports compose through this data; they do not recompute it (issue #248).
    # Issue #1058: score-only callers (VOI sweep) never read the series, so
    # skip the ~77k asdict calls per run when the flag is False (DP#13: the
    # default True preserves existing behaviour; False is explicit opt-in).
    if include_year_by_year:
        from dataclasses import asdict
        year_by_year = [asdict(yr) for yr in results]
    else:
        year_by_year = []

    # Issue #679: the solvency verdict travels WITH the ranking row, so no
    # caller can read `net_benefit` without `ruined` being right there beside
    # it. Signalled as DATA, never by raising -- issue #657's `except
    # Exception: score = -inf` would swallow an exception here and rank a
    # RUINED strategy as merely a bad one, which is precisely the
    # "crashing is indistinguishable from bad" defect that bug is about.
    solvency = summarize_solvency(results)
    # Issue #707: the decumulation shortfall verdict travels WITH the ranking
    # row, right beside `solvency`/`ruined`, so no caller can read
    # `net_benefit` without `exhausted` being right there beside it. Signalled
    # as DATA, never by raising -- same reason as solvency above.
    drawdown_shortfall = summarize_drawdown_shortfall(results)
    # Issue #758: the runway verdict (months-to-ruin) travels WITH the ranking
    # row, right beside `solvency`/`ruined` and `drawdown_shortfall`/`exhausted`.
    # Composes #679's solvency fold into a months figure -- the number a
    # household actually wants before signing a mortgage, and the one that
    # decides whether a bad year forces the sale of the house. The shock date
    # is read off the config's dated income segments (#674); the projection's
    # start calendar year off the config. Signalled as DATA, never by raising
    # -- same reason as solvency/drawdown above (issue #657).
    from runway import compute_runway, shock_date_from_members
    shock_date = shock_date_from_members(config.family_members)
    runway = compute_runway(results, shock_date=shock_date,
                            start_year=config.start_year)

    # Issue #170: the RRSP-refusal verdict travels WITH the ranking row, right
    # beside drawdown_shortfall/solvency -- a scenario whose declared RRSP
    # contributions were clipped to room must be readable off the row, not
    # rediscovered from the source. Signalled as DATA (same bridge as #707).
    from rules_contributions import summarize_rrsp_refusal
    rrsp_refusal = summarize_rrsp_refusal(results)
    # Issue #286: the RRSP deduction carry-forward verdict travels with the
    # row too (same bridge as rrsp_refusal above).
    from rules_contributions import summarize_rrsp_deduction_carry_forward
    rrsp_carry_forward = summarize_rrsp_deduction_carry_forward(results)
    # Issue #488: the best deduction schedule for the declared one-off RRSP
    # contributions travels with the row (absent -- no key at all -- when the
    # household declares none, so every other row is unchanged).
    from deduction_schedule import summarize_deduction_schedule
    deduction_schedule = summarize_deduction_schedule(config, results,
                                                      sim.deduct_later)

    row = {
        'strategy': name,
        'year_by_year': year_by_year,
        'solvency': solvency,
        'ruined': solvency['ruined'],
        'drawdown_shortfall': drawdown_shortfall,
        'exhausted': drawdown_shortfall['exhausted'],
        'rrsp_refusal': rrsp_refusal,
        'rrsp_deduction_carry_forward': rrsp_carry_forward,
        'runway': runway.to_dict(),
        'total_invested': final.total_assets + final.total_debt - final.non_reg_balance,
        'TFSA': final.total_tfsa,
        'RRSP': final.primary_rrsp,
        'Spousal_RRSP': final.spousal_rrsp,
        'RESP': final.resp_balance,
        'Non_Reg': final.non_reg_balance,
        'total_debt': final.total_debt,
        'sm_deductible_debt': final.heloc_balance,
        'readvanceable_mortgage': use_readvanceable,
        'deduct_later': deduct_later,
        'rrsp_total_savings': total_rrsp_savings,
        'sm_10yr_savings': total_sm_savings,
        'future_value': final.total_assets,
        'net_benefit': net_benefit,
        # Issue #672: reported ALONGSIDE net_benefit, always -- see the
        # comment at after_tax_estate's computation above.
        'after_tax_estate': after_tax_estate,
        'objective_name': objective.name,
        'objective_score': objective_score,
    }
    if deduction_schedule is not None:
        row['deduction_schedule'] = deduction_schedule
    return row


# ── CLI Entry Point ──────────────────────────────────────────────────────────

def _cashout_for_ltv(cfg: Dict, ltv: float) -> float:
    """Cash-out implied by refinancing the base mortgage up to ``ltv`` (>= 0)."""
    house_value = cfg.get('property', {}).get('house_value', 0)
    orig_mortgage = cfg.get('property', {}).get('mortgage_balance', 0)
    return cash_out_to_reach(ltv, house_value=house_value, mortgage=orig_mortgage)


def _scenario_overlay(cfg: Dict, ltv: float, label: str) -> ScenarioOverlay:
    """Build the authoritative ScenarioOverlay for refinancing ``cfg`` to ``ltv``.

    Issue #259: this is the SINGLE place optimize.py derives a refinance
    scenario, so it routes through the same ``build_overlay_config`` /
    ``apply_overlay`` machinery as ``simulate.py`` (cash-out -> mortgage debt,
    proceeds invested; #664: margin_available reduced by the same cash-out,
    not inflated). ``mortgage_rate`` is taken from the base cfg so the
    overlay does not silently change the rate.

    Issue #655: ``ltv`` here is an exploratory sweep level (the household has
    not committed to it), not a specific declared refinance option, so the
    amortization uses ``refinance_amortization_fallback`` (real declared
    ``property.refinance_amortization_years`` if present, else the DP#13
    round placeholder) rather than requiring one -- apply_overlay itself
    stays strict for callers that DO have a specific declared option.
    """
    return ScenarioOverlay(
        label=label,
        cash_out=_cashout_for_ltv(cfg, ltv),
        mortgage_rate=cfg.get('property', {}).get('mortgage_rate', 0.05),
        ltv=ltv,
        refinance_amortization_years=refinance_amortization_fallback(cfg),
    )


# Issue #846: the generic LTV ladder this module sweeps when the household has
# NOT declared decisions.mortgage.refinance_options. It is a discovery device --
# an opinion about where to look, authored by this tool, not by the household --
# so a contract that DOES declare its refinance options outranks it outright
# (DP#13: a default is a fallback for absent input, never a way to coerce a
# supplied one).
DEFAULT_LTV_LADDER = [0.0, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]


def declared_refinance_candidates(cfg: Dict) -> List[Dict]:
    """The household's DECLARED refinance options, resolved to candidate rows.

    DP#9: the ONE mapping from ``decisions.mortgage.refinance_options`` to
    candidates, routed through ``discover_anchors`` -- so every surface that
    scores a declared option (the LTV exploration's #853 union AND the #845
    structure cross) agrees on what that option MEANS (its derived ``ltv`` from
    ``cash_out``; a contract option declares no ``ltv`` of its own, #497).

    Returns the declared options ONLY -- no auto-discovered ladder. Issue #853's
    union (declared options ANNOTATE the swept curve) is a property of the LTV
    EXPLORATION table (``refinance_candidates``), not of every consumer: the
    #845 structure cross deliberately scores structures at the declared options
    only, because each cell is a full simulation and the notary-day structural
    choice is compared "A vs B at the leverage you would actually pick", not
    across a 7-rung ladder nobody asked for.
    """
    from scenario_discovery import discover_anchors
    return [{
        'id': o['id'],
        'label': o['label'],
        'cash_out': o['cash_out'],
        'ltv': o['ltv'],
        'source': 'declared',
    } for o in discover_anchors(cfg)['refinance']]


def refinance_candidates(cfg: Dict, ltv_steps: List[float] = None) -> List[Dict]:
    """The refinance candidates optimize.py's refinance analysis explores.

    Issue #846: ``decisions.mortgage.refinance_options`` was a schema-validated,
    schema-REQUIRED contract leaf that input_contract.py faithfully mapped onto
    ``cfg['scenarios']['refinance']`` -- and that NOTHING in optimize.py ever
    read. Measured before this fix: raising a declared option's ``cash_out``
    from $50,000 to $400,000 left every number optimize.py printed byte-
    identical, because the LTV sweep substituted the hardcoded ladder
    above for the household's declaration. The household could not influence the
    optimizer's refinance analysis at all -- "parsed, mapped, then never passed"
    (AGENTS.md), the same defect family as #713/#714/#830.

    Issue #853 / DP#33 -- a declaration is a LENS, not a BLINDFOLD. #846 made a
    declared candidate list REPLACE the ladder outright, so a household that
    declared ``{no_cash_out, cash_out_80}`` never learned that 50/60/70% LTV
    existed at all -- if the optimum lived at 70%, they saw only their own two
    guesses ranked against each other and concluded the better guess was optimal.
    So now the household's declaration ANNOTATES the full sweep instead of
    truncating it: the whole ``DEFAULT_LTV_LADDER`` is explored, each declared
    option MARKS the rung it coincides with (or is INSERTED in situ when it falls
    between rungs), and every row is flagged so ``_print_refinance_basis`` can put
    a ``★`` beside the household's own options. The declaration then shows both
    "how do my options compare to each other" AND "where do they sit on the whole
    curve" -- including whether a rung they did NOT declare beats both.

    ``ltv_steps`` (an explicit caller-supplied ladder) still wins over BOTH the
    declaration and the union -- it is a direct instruction from a caller that has
    already decided exactly what to sweep -- but ``_print_refinance_basis`` then
    says so loudly rather than quietly presenting the ladder as though it were the
    declaration (#845: never two contradictory authoritative answers from one run).

    Returns one dict per candidate: ``{id, label, cash_out, ltv, source, declared,
    declared_id, declared_label, annotated}``. ``source`` is ``'declared'`` (an
    inserted between-rung option the household typed) or ``'ladder'`` (a swept
    rung); ``declared`` marks any rung a declaration lands on; ``annotated`` is
    True whenever the declaration was unioned over the sweep (the #853 default).
    """
    declared = cfg.get('scenarios', {}).get('refinance', [])
    if ltv_steps is None and declared:
        # DP#33 (#853): union the declared options OVER the full ladder rather
        # than replacing it.
        from scenario_discovery import annotate_declared_over_sweep
        swept = [_ladder_candidate(cfg, ltv) for ltv in DEFAULT_LTV_LADDER]
        return annotate_declared_over_sweep(swept, declared_refinance_candidates(cfg),
                                            key='ltv')

    if ltv_steps is None:
        ltv_steps = DEFAULT_LTV_LADDER
    # No declaration (or an explicit caller ladder): a plain sweep. DP#32/#674:
    # emit the same annotation keys as the union branch so every consumer can
    # subscript them unconditionally -- here they are all the "not declared"
    # value, never absent.
    return [_ladder_candidate(cfg, ltv, annotated=False) for ltv in ltv_steps]


def _ladder_candidate(cfg: Dict, ltv: float, annotated: bool = True) -> Dict:
    """One swept LTV-ladder rung with its #853 annotation keys (issue #853).

    ``annotated`` is True when this rung is part of a declaration-annotated union
    (the #853 default) and False for a plain ladder-only sweep, so
    ``_print_refinance_basis`` can tell "the full curve with your options marked"
    apart from "a generic ladder / an explicit override".
    """
    return {
        'id': f'ltv_{ltv:.2f}',
        'label': f'LTV {ltv:.0%}',
        'cash_out': _cashout_for_ltv(cfg, ltv),
        'ltv': ltv,
        'source': 'ladder',
        'declared': False,
        'declared_id': None,
        'declared_label': None,
        'annotated': annotated,
    }


def _candidate_overlay(cfg: Dict, candidate: Dict) -> ScenarioOverlay:
    """The authoritative ScenarioOverlay for ONE refinance candidate (#846).

    Same construction ``_scenario_overlay`` makes for a swept LTV level -- it is
    ``cash_out``, not ``ltv``, that ``apply_overlay`` books as mortgage debt and
    invests, so a declared option carrying a real ``cash_out`` routes through the
    identical machinery with no special case (DP#9).
    """
    return ScenarioOverlay(
        label=candidate['label'],
        cash_out=candidate['cash_out'],
        mortgage_rate=cfg.get('property', {}).get('mortgage_rate', 0.05),
        ltv=candidate['ltv'],
        refinance_amortization_years=refinance_amortization_fallback(cfg),
    )


def _sweep_ltv(cfg: Dict, input_path: str = "input.json",
               ltv_steps: List[float] = None,
               objective: ObjectiveFunction = None) -> List[Dict]:
    """Run strategies at each refinance candidate.

    At each candidate, the cash-out increases margin_available and the
    mortgage_balance grows. This lets us compare strategies across
    all refinance levels.

    Issue #846: the candidates come from ``refinance_candidates`` -- the
    household's declared ``decisions.mortgage.refinance_options`` when it
    declared any, else this module's generic ``DEFAULT_LTV_LADDER``. Before this
    fix the ladder was unconditional, so a declared option was silently ignored
    and this table contradicted the structure ranking (#845).

    Returns list of results dicts with 'ltv' field added.

    Args:
        objective: ObjectiveFunction for scoring (default: MAX_NET_BENEFIT).
        ltv_steps: explicit ladder; overrides BOTH the declaration and the
            default (and is reported as such -- see _print_ltv_exploration).
    """
    candidates = refinance_candidates(cfg, ltv_steps)
    declared_count = len(cfg.get('scenarios', {}).get('refinance', []))

    # Each refinance candidate is an INDEPENDENT run_optimization fold; build
    # the scenario list and run them across cores (perf), collecting IN INPUT
    # ORDER. A candidate that ``run_optimization`` REFUSES (the two typed,
    # EXPECTED infeasibilities below) comes back as a ``_ScenarioRefused`` from
    # its worker rather than aborting the whole pool -- the SAME graceful,
    # per-candidate refusal the serial sweep recorded (#891). Any OTHER
    # exception still propagates (fail loud, #657): the worker does not catch it.
    scenarios = []
    for candidate in candidates:
        # issue #259: derive the scenario through the SAME authoritative overlay
        # path as the headline and simulate.py (build_overlay_config), so
        # cash-out → mortgage debt, proceeds invested, margin not inflated.
        overlay = _candidate_overlay(cfg, candidate)
        scenarios.append((candidate, overlay, {
            # #292: names this task in a PoolStallError (distinct per sweep).
            'label': f"ltv #{len(scenarios)} candidate {candidate['id']}",
            'kwargs': dict(cfg=cfg, input_path=input_path, objective=objective,
                           overlay=overlay),
            # Issue #891: a DECLARED candidate whose cash-out breaches the 80%
            # charge limit is REFUSED-and-SKIPPED, not fatal -- exactly the
            # graceful refusal the (refinance x structure) cross already records
            # in _compose_structure_cell. build_overlay_config -> apply_overlay
            # raises these two typed, EXPECTED infeasibilities; the worker
            # records the reason IN WORDS (DP#32/#681) and the sweep moves on,
            # so ONE infeasible declared option can no longer abort the whole
            # sweep and hide every feasible rung below it.
            'catch_refusals': True,
        }))

    all_results = []
    for (candidate, overlay, _payload), outcome in zip(
            scenarios, _map_scenarios([s[2] for s in scenarios])):
        if isinstance(outcome, _ScenarioRefused):
            all_results.append({
                'ltv': candidate['ltv'],
                'cashout': overlay.cash_out,
                'refinance_id': candidate['id'],
                'refinance_label': candidate['label'],
                'refinance_source': candidate['source'],
                'refinance_declared': candidate['declared'],
                'refinance_declared_id': candidate['declared_id'],
                'refinance_declared_label': candidate['declared_label'],
                'refinance_annotated': candidate['annotated'],
                'refinance_declared_count': declared_count,
                # Issue #891: NO net_benefit -- this is a refusal marker, not a
                # scored data point; _print_ltv_exploration keeps it out of the
                # ranking tables and names it in a loud NOT SCORED notice.
                'refinance_refused': True,
                'refinance_refusal': outcome.reason,
            })
            continue

        ltv_results = outcome
        # Add LTV info to each result
        for r in ltv_results:
            r['ltv'] = candidate['ltv']
            r['cashout'] = overlay.cash_out
            # issue #846: every row records WHICH candidate produced it and
            # where that candidate came from, so the printed basis is read off
            # the same rows whose net_benefit is reported -- not re-derived, and
            # so unable to disagree with them (DP#9).
            r['refinance_id'] = candidate['id']
            r['refinance_label'] = candidate['label']
            r['refinance_source'] = candidate['source']
            # issue #853 / DP#33: carry the annotation so the printed basis can
            # mark which rungs are the household's own declared options, in situ
            # on the full swept curve, rather than truncating the curve to them.
            r['refinance_declared'] = candidate['declared']
            r['refinance_declared_id'] = candidate['declared_id']
            r['refinance_declared_label'] = candidate['declared_label']
            r['refinance_annotated'] = candidate['annotated']
            r['refinance_declared_count'] = declared_count
            all_results.append(r)

    return all_results


# Issue #890 removed ``_print_narrowing_notice``. #846 gave optimize.py a loud
# "declared candidates REPLACED the auto-discovered exploration" notice; #853
# then excluded ``refinance`` from it (optimize.py's LTV table unions the
# declared options over the ladder). #890 completed DP#33 for the other three
# dimensions -- mortgage / strategy / resp_action now ANNOTATE their sweep in
# ``discover_anchors`` too -- so NO declared dimension narrows in optimize.py and
# the notice had nothing left to say (its output was unreachable, DP#9). The one
# surface where a declaration still narrows -- ``refinance`` in simulate.py's
# grid -- keeps the notice there (``simulate.print_discovery`` ->
# ``format_narrowings``); optimize.py no longer emits one.


def _print_headline_basis(cfg: Dict, ltv_max: float) -> None:
    """The RANKED STRATEGIES banner, and the plan it was actually computed on.

    Issue #845: this header used to read ``(current LTV: 80%)`` -- and 80% is
    ``ltv_max``, the MAXIMUM this household may borrow to, not the LTV it is
    currently at (52% on the shipped example). ``run_income_scenario_
    exploration`` refinances every strategy TO ``ltv_max``, so the table's basis
    is a maximum cash-out refinance: close to the opposite of "current". Naming
    the cash-out DOLLARS beside it makes the plan being ranked unmistakable.

    Issue #846: this table, unlike the LTV EXPLORATION, does NOT yet honour
    ``decisions.mortgage.refinance_options`` -- it pins to ``ltv_max`` for every
    household. Stated rather than left to be discovered, so a household that
    declared a no-cash-out option cannot read a max-cash-out ranking as its own
    plan. Making the headline honour the declaration is real follow-up work (it
    needs a decision about WHICH declared option the headline ranks at), not
    something to fake with a label.
    """
    without_other_debts = cfg.get('property', {}).get('ltv_max', 0.80)
    has_home = cfg.get('property', {}).get('house_value', 0) > 0
    lowered = has_home and ltv_max < without_other_debts
    print(f"  🏆 RANKED STRATEGIES — every strategy refinanced to MAX LTV "
          f"{format_ltv(ltv_max)} (cash-out ${_cashout_for_ltv(cfg, ltv_max):,.0f})")
    print(f"{'=' * 120}")
    if lowered:
        print(f"  ⚠️  The home already secures other debts, which lower the maximum from "
              f"{without_other_debts:.0%} (cash-out "
              f"${_cashout_for_ltv(cfg, without_other_debts):,.0f}):")
        print(f"      a home-equity line with a drawn balance, or a secured line of credit.")
    declared = cfg.get('scenarios', {}).get('refinance', [])
    if declared:
        print(f"  ⚠️  BASIS: ltv_max — NOT the {len(declared)} option(s) you declared at")
        print(f"      decisions.mortgage.refinance_options. See LTV EXPLORATION above for those,")
        print(f"      ranked head-to-head. These two tables model DIFFERENT plans (#845/#846).")


def _print_estate_ranking(results_sorted: List[Dict], results: List[Dict]) -> None:
    """Issue #672: the same strategies, ranked by ``max_after_tax_estate``
    instead of ``net_benefit`` -- printed side by side with the RANKED
    STRATEGIES table above, not as a replacement for it (DP#22: the optimizer
    ranks, it doesn't choose; the two objectives answer different questions
    and the user picks which one matters to them).

    ``net_benefit`` prices the registered balances and the SM sleeve through
    the estate path (#290/#1034), so the registered rollover elections move
    it; it still prices the non-reg pot with its own marginal_rate and does
    not price the TFSA successor holder, principal-residence designation or
    life insurance at all. Called only when
    ``objective.estate_is_declared(cfg)`` (a contract-sourced run always
    declares ``estate`` -- it is a required schema key).
    """
    print(f"\n{'=' * 120}")
    print(f"  🏛️  AFTER-TAX ESTATE — same strategies, ranked by what reaches your heirs (issue #672)")
    print(f"{'=' * 120}")
    print(f"  net_benefit above prices your registered plans' rollover, but NOT every estate election")
    print(f"  you declared (the non-reg pot's rollover, successor holder, PR designation, insurance).")
    print(f"  This ranks the SAME strategies by max_after_tax_estate: the ITA s.70(5)/s.146(8.8) deemed")
    print(f"  disposition applied to the terminal balance sheet, given those elections.")

    estate_sorted = sorted(results, key=lambda r: r.get('after_tax_estate', 0), reverse=True)
    print(f"\n  {'#':<3} {'Strategy':<55} {'Net benefit':>13} {'After-tax estate':>18}")
    print(f"  {'-' * 95}")
    for i, r in enumerate(estate_sorted):
        name = r.get('strategy', '?')
        if r.get('deduct_later'):
            name += ' 📋'
        print(f"  {i+1:<3} {name:<55} ${r.get('net_benefit', 0)/1000:>10,.0f}k "
              f"${r.get('after_tax_estate', 0)/1000:>15,.0f}k")

    if results_sorted and estate_sorted:
        top_net = results_sorted[0]
        top_estate = estate_sorted[0]
        same_strategy = (top_net.get('strategy') == top_estate.get('strategy')
                          and top_net.get('deduct_later') == top_estate.get('deduct_later'))
        if not same_strategy:
            print(f"\n  ⚠️  THE TWO OBJECTIVES DISAGREE on the top strategy:")
            print(f"      net_benefit ranks first:          {top_net.get('strategy', '?')}"
                  f"{' 📋' if top_net.get('deduct_later') else ''}")
            print(f"      max_after_tax_estate ranks first: {top_estate.get('strategy', '?')}"
                  f"{' 📋' if top_estate.get('deduct_later') else ''}")

    print()


def _apply_income_scenario(cfg: Dict, income_scenario: Dict) -> Dict:
    """DP#18: overlay one income scenario onto a base config -- returns a
    MODIFIED COPY, never replaces the base outright.

    ``income_scenario`` is one entry of ``scenario_discovery.discover_anchors
    (cfg)['income']`` (keys: id, label, primary_income, spouse_income,
    primary_segments, spouse_segments). A role with no segments (``[]``, the
    empty-list convention ``_convert_income_scenarios`` uses for "this
    scenario did not override this person") is left exactly as the base
    config states it, never coerced to 0 (DP#32; #665's "job loss for one
    earner must not silently zero the other earner's income" finding).

    Issue #674 fix: a role WITH segments no longer overwrites
    ``gross_income`` directly (that was the flat-forever bug -- a "job
    loss" scenario could only ever mean "permanently lower income for the
    whole projection"). It instead attaches ``income_segments`` -- the
    dated, kind-classified schedule -- alongside the untouched base
    ``gross_income``. ``simulation.py``'s ``_income_components_for_year``
    consults ``income_segments`` first for whatever calendar year it is
    asked about, and falls back to the base (salary-grown) ``gross_income``
    for any year -- or any part of a year -- no segment covers. This is
    what lets a scenario express "N months of EI, then re-employment" and
    lets RRSP-room accrual tell an EI dollar from an employment dollar
    (ITA s.146(1); ``EARNED_INCOME_KINDS``).
    """
    cfg_variant = deepcopy(cfg)
    members = cfg_variant.get('family', {}).get('members', [])
    # Subscript, not ``.get(..., [])``: BOTH producers of an income anchor
    # (``_convert_income_scenarios`` and the auto-discovered baseline
    # ``_discover_income_scenarios``) always emit these keys -- `[]` where
    # the scenario overrides nobody. So an absent key is not "no override",
    # it is a broken producer, and it must crash rather than silently drop
    # a schedule the household declared (DP#32; #665's "parsed, mapped,
    # then never passed").
    primary_segments = income_scenario['primary_segments']
    spouse_segments = income_scenario['spouse_segments']
    for m in members:
        if m.get('role') == 'primary' and primary_segments:
            m['income_segments'] = primary_segments
        elif m.get('role') == 'spouse' and spouse_segments:
            m['income_segments'] = spouse_segments
    return cfg_variant


def _one_fold_per_income(cfg: Dict, income_scenarios: List[Dict],
                         input_path: str, objective,
                         build_task, tag) -> List[Dict]:
    """Issue #665: the per-income fold, spelled ONCE (DP#9).

    Each declared income scenario is an INDEPENDENT ``run_optimization`` fold.
    ``build_task(cfg_variant, inc, index)`` returns that scenario's own
    parameters -- ``{'label': ..., 'kwargs': {...}, ...}``, the extra keys
    riding along for the caller's tagging -- and ``tag(row, inc, task)`` writes
    that scenario's facts onto each of its rows. Folds are tagged and collected
    IN INPUT ORDER and the union is ranked, byte-identical to the serial loop
    this replaces.

    Two explorations cross income scenarios (``_sweep_income_scenario``,
    ``_sweep_mortgage_structure``), and the enumeration, the pool and the
    ordering are the same walk in both: one place, so they cannot drift.
    """
    scenarios = []
    for inc in income_scenarios:
        cfg_variant = _apply_income_scenario(cfg, inc)
        task = build_task(cfg_variant, inc, len(scenarios))
        scenarios.append((inc, task, {
            'label': task['label'],
            'kwargs': dict(cfg=cfg_variant, input_path=input_path,
                           objective=objective, **task['kwargs'])}))
    all_results: List[Dict] = []
    for (inc, task, _payload), results in zip(
            scenarios, _map_scenarios([s[2] for s in scenarios])):
        for r in results:
            tag(r, inc, task)
        all_results.extend(results)
    all_results.sort(key=lambda r: ranking_key(r, r.get('net_benefit', 0)), reverse=True)
    return all_results


def _sweep_income_scenario(cfg: Dict, input_path: str = "input.json",
                           objective: ObjectiveFunction = None,
                           ltv_max: float = None) -> List[Dict]:
    """Run the full optimizer once per declared income scenario (issue #665).

    ``decisions.income[]`` in the input contract exists so a household can
    ask the risk question a ranked table cannot otherwise answer: "does the
    recommended strategy survive a salary cut, or a job loss covered only by
    EI?" Before this fix, ``input_contract.py`` mapped the block to
    ``cfg['scenarios']['income']`` and NOTHING downstream ever read it --
    ``run_optimization`` always ran the base config's income only, so every
    declared scenario was silently discarded and the ranked table never
    contained the answer the household actually asked for.

    Uses ``scenario_discovery.discover_anchors(cfg)['income']`` as the ONE
    source of income scenarios -- the same list ``simulate.py``'s
    ``enumerate_overlays``/``build_all_overlays`` already consume (DP#8: one
    mapping, not a second one invented here). When the contract declares NO
    income scenarios, ``discover_anchors`` still returns exactly one entry
    (an auto-discovered "current income" scenario) -- there is always at
    least one scenario to run, made explicit by data, never an implicit
    ``or [None]``-style default (DP#13/DP#32: see optimizer.py's
    ``GridOptimizer.optimize`` for the same fix applied to that engine).

    Returns the UNION of every income scenario's ranked results (N income
    scenarios x M discovered strategies), each result tagged with
    ``income_scenario_id``/``income_scenario_label`` so callers can group by
    scenario and see whether the winning strategy changes (DP#29).
    """
    from scenario_discovery import discover_anchors
    income_scenarios = discover_anchors(cfg)['income']
    if ltv_max is None:
        ltv_max = max_refinance_ltv(cfg)

    def build_task(cfg_variant, inc, index):
        overlay = _scenario_overlay(cfg_variant, ltv_max,
                                    label=f"LTV {ltv_max:.0%}")
        return {'label': f"income_scenario #{index} {inc['id']}",
                'kwargs': {'overlay': overlay},
                'overlay': overlay}

    def tag(r, inc, task):
        r['income_scenario_id'] = inc['id']
        r['income_scenario_label'] = inc['label']
        r['income_primary'] = inc.get('primary_income')
        r['income_spouse'] = inc.get('spouse_income')
        # Issue #789: tag each result with the cash_out DOLLARS and LTV of the
        # scenario that produced it (the overlay applied at ltv_max), so every
        # report consumer (category_bests, optimal_refi_level, the execution
        # plan, the cash-flow re-simulation) labels each entry from the SAME row
        # whose net_benefit/year_by_year it reports -- one source of truth
        # (DP#9). Pre-#789 the rows carried neither key, so _category_bests read
        # r.get('cash_out', 0) -> 0 for every row and labelled the
        # max-refinance winner "No Refinance".
        r['cash_out'] = task['overlay'].cash_out
        r['ltv'] = ltv_max

    return _one_fold_per_income(cfg, income_scenarios, input_path, objective,
                                build_task, tag)


def run_runway_sweep(cfg: Dict, shock_dates: List[_date],
                     input_path: str = "input.json",
                     objective: ObjectiveFunction = None,
                     ltv_max: float = None) -> List[RunwayCurvePoint]:
    """Sweep the shock DATE (issue #758, hard part #5): re-run the household's
    ONE authored income-shock scenario with its dated segments shifted to
    begin on each date in ``shock_dates``, and return the runway curve.

    The same household has different runway for a shock today vs in 12
    months -- assets have grown, debts amortized, an obligation may have
    ended. Rather than ask the household to hand-author one
    ``decisions.income[]`` entry per shifted date, this re-uses the single
    authored shock shape and shifts its ``from``/``to`` dates by the same
    delta (``runway.shift_income_scenario_dates``, DP#9: one shock shape,
    swept by data). DP#18: each variant is the base config + a date-shifted
    income overlay, never a rebuild from scratch.

    For each shock date, the WINNING strategy's runway is reported (the
    strategy the household would actually run). Returns one
    :class:`RunwayCurvePoint` per shock date, in the order supplied.

    Returns ``[]`` when the household authored no dated shock scenario at
    all (no ``decisions.income[]`` entry carries any segments) -- there is
    nothing to sweep, and the caller says so rather than inventing a shock.
    """
    from scenario_discovery import discover_anchors
    income_scenarios = discover_anchors(cfg)['income']
    # The shock scenario is the first income anchor that actually overrides
    # anyone's income with dated segments. The auto-discovered baseline
    # carries empty segment lists (no override), so it is skipped.
    shock = None
    for s in income_scenarios:
        if s['primary_segments'] or s['spouse_segments']:
            shock = s
            break
    if shock is None:
        return []

    all_segs = list(shock['primary_segments']) + list(shock['spouse_segments'])
    # Explicit absence test (DP#32): a segment always carries 'from'
    # (#674's _require); min over a non-empty list.
    original = min(_date.fromisoformat(seg['from']) for seg in all_segs)
    if ltv_max is None:
        ltv_max = max_refinance_ltv(cfg)

    points: List[RunwayCurvePoint] = []
    for new_date in shock_dates:
        shifted = dict(shock)
        shifted['primary_segments'] = (
            shift_income_scenario_dates(shock['primary_segments'], original, new_date)
            if shock['primary_segments'] else [])
        shifted['spouse_segments'] = (
            shift_income_scenario_dates(shock['spouse_segments'], original, new_date)
            if shock['spouse_segments'] else [])
        cfg_variant = _apply_income_scenario(cfg, shifted)
        overlay = _scenario_overlay(cfg_variant, ltv_max, label=f"LTV {ltv_max:.0%}")
        results = run_optimization(cfg_variant, input_path, objective=objective,
                                    overlay=overlay)
        # The winner's runway (the strategy the household would actually run).
        best = max(results, key=lambda r: r.get('net_benefit', 0))
        rw = best.get('runway', absent_runway())
        bracket = rw.get('runway_months_bracket')
        if bracket is None:
            bracket = (None, None)
        points.append(RunwayCurvePoint(
            shock_date=new_date,
            runway_months=rw.get('runway_months'),
            runway_months_bracket=tuple(bracket) if rw.get('engaged') else (None, None),
            stress_begins_months=rw.get('stress_begins_months'),
            survives_horizon_months=rw.get('survives_horizon_months'),
            engaged=rw.get('engaged', False),
            unengaged_reason=rw.get('unengaged_reason'),
        ))
    return points


def _apply_structure_scenario(cfg: Dict, structure: Dict) -> Dict:
    """DP#18: overlay ONE candidate mortgage structure onto ``cfg`` --
    returns a MODIFIED COPY, never replaces the base outright (issue #687).

    ``structure`` is one entry of ``scenario_discovery.discover_anchors
    (cfg)['mortgage_structure']`` -- delegates the actual charge-split math
    and both OSFI B-20 refusal checks to ``property_structure.
    apply_structure_overlay`` (DP#9: one mechanism, not one per caller).
    """
    from property_structure import apply_structure_overlay
    cfg_variant = deepcopy(cfg)
    cfg_variant['property'] = apply_structure_overlay(cfg_variant.get('property', {}), structure)
    return cfg_variant


def _apply_sourcing_scenario(cfg: Dict, structure: Dict) -> Dict:
    """DP#18: overlay ONE candidate structure onto a config whose refinance
    overlay has ALREADY been applied -- returns a MODIFIED COPY (#845/#849).

    The cash-out counterpart of ``_apply_structure_scenario``: delegates to
    ``property_structure.apply_sourcing_overlay``, which splits the surplus the
    refinance just advanced between an amortizing advance and a revolving
    draw at a FIXED registered charge (DP#9: the math lives in ONE place, next
    to ``apply_structure_overlay``, not here).
    """
    from property_structure import apply_sourcing_overlay
    cfg_variant = deepcopy(cfg)
    cfg_variant['property'] = apply_sourcing_overlay(cfg_variant.get('property', {}), structure)
    return cfg_variant


def structure_refinance_bases(cfg: Dict) -> List[Dict]:
    """The refinance option(s) the STRUCTURE ranking is scored at (#845).

    #845's defect: ``explore('mortgage_structure', ...)`` scored every
    structure at the household's CURRENT charge, silently ignoring
    ``decisions.mortgage.refinance_options`` -- so the irreversible,
    notary-day structural choice was ranked at a leverage the report does not
    recommend, and a structure with no way to source the surplus at that
    leverage was partly measured on "cannot execute this plan" rather than on
    "worse at equal leverage".

    So: a household that DECLARED refinance options gets its structures scored
    at EACH of them (``declared_refinance_candidates``, the same one mapping the
    LTV table uses -- DP#9, the two surfaces cannot disagree about what a
    declared option means). A household that declared none keeps EXACTLY
    today's single basis -- its current charge, cash-out $0, no overlay
    applied at all (DP#13: a default is a fallback for absent input, never a
    way to coerce a supplied one; and this exploration must not sprout a
    7-rung generic ladder nobody asked for).

    Issue #853 note: the LTV EXPLORATION table (``refinance_candidates``) unions
    the declared options OVER the full ladder and marks them ★ in situ (DP#33).
    This structure cross deliberately does NOT -- it scores structures at the
    DECLARED options only. Each cell here is a full simulation, and the notary-
    day structural choice is compared "A vs B at the leverage you would actually
    pick" (#849), not across a ladder that would quadruple an already-expensive
    cross. Both surfaces still resolve a declared option through the same
    ``declared_refinance_candidates`` mapping, so DP#9 holds: they agree on what
    each declared option MEANS, they differ only in breadth.
    """
    declared = cfg.get('scenarios', {}).get('refinance', [])
    if declared:
        return declared_refinance_candidates(cfg)

    prop = cfg.get('property', {})
    house_value = prop.get('house_value', 0)
    mortgage_balance = prop.get('mortgage_balance', 0)
    return [{
        'id': 'current_charge',
        'label': 'Current charge (no refinance option declared)',
        'cash_out': 0.0,
        'ltv': (mortgage_balance / house_value) if house_value > 0 else 0.0,
        'source': 'current',
    }]


def structure_refinance_cells(cfg: Dict) -> List[Dict]:
    """The (refinance option x structure) cross this ranking scores (#845/#849).

    One cell per pair, in declaration order, each:
        {basis, structure, cfg, refusal}

    ``cfg`` is the composed scenario config -- the refinance overlay applied
    FIRST (the charge grows to that option's cash-out), THEN the structure
    split -- or ``None`` when the pair was REFUSED, in which case ``refusal``
    says why IN WORDS (DP#32/#681: a cell the engine would not simulate is
    named and explained, never silently dropped from a ranking).

    Issue #1075: a structure that declares ``tranches`` (the 3-tranche
    readvanceable form) expands into ONE cell PER SWEEP POINT -- each a
    concrete ``{house, investment, line}`` split of the basis's charge,
    enumerated by ``_tranche_sweep_points`` -- so the optimizer can GENERATE
    the tranche amounts, not merely rank fixed ones. All points share the
    structure's ``id``, so the existing per-structure ranking groups them and
    the winning row carries its own ``tranche_amounts``.

    Pure: composes configs, runs no simulation. ``run_mortgage_structure_
    exploration`` scores these cells and ``_print_structure_report`` reports
    the refusals from the SAME list, so what was scored and what was refused
    cannot disagree (DP#9).
    """
    from scenario_discovery import discover_anchors
    anchors = discover_anchors(cfg)
    cells: List[Dict] = []
    for basis in structure_refinance_bases(cfg):
        for structure in anchors['mortgage_structure']:
            cells.extend(_compose_structure_cell(cfg, basis, structure))
    return cells


def _tranche_sweep_points(cfg: Dict, structure: Dict) -> List[Dict]:
    """Issue #1075: enumerate the concrete 3-tranche splits the optimizer
    sweeps for ONE tranches-declared structure at ONE refinance basis.

    The split is of the basis's POST-REFINANCE charge, and BOTH axes move:

      - the HOUSE amount is swept from its floor up to the charge: the
        floor is the house tranche's declared ``min_house_floor``, defaulting
        to 60% of the charge (``property_structure._tranche_house_floor``),
        and the steps are fixed 25k increments (coarsened to 50k/100k while
        the house x split product would exceed ``_TRANCHE_SWEEP_CELL_CAP``
        cells -- the optimizer stays fast, and a range that cannot fit
        refuses loudly instead of silently dropping points, DP#32). The
        charge and the cash-back threshold are always ON the grid, so the
        incentive-boundary point is evaluated. The house tranche's
        ``min_amount`` is NOT the floor anymore: it is the CASH-BACK
        THRESHOLD, and putting the house mortgage below it -- FORGOING the
        incentive -- is exactly the trade-off this sweep prices;
      - the SURPLUS (charge - house) is split between the deductible
        investment tranche and the line at 10% steps (0..100%, 11 points --
        the finer grid replacing the old 5-point 25% ladder, so a 10% step
        is reachable).

    Each point's amounts SUM to the charge by construction (a partition,
    DP#18); the overlay's own sum check is the backstop. Each point also
    carries the cash-back facts it was scored at -- ``cash_back_amount`` /
    ``cash_back_threshold`` (read off the declared origination cash-back
    flow, when one is CONDITIONAL on the house amount; None otherwise) and
    ``cash_back_credited`` (house >= the threshold) -- the cell composition
    withholds the inflow when the credit is forgone, and the report states
    the verdict beside the winning split (DP#9: the printed verdict is the
    condition the printed net benefit was scored under).

    Returns one dict per point, each a copy of ``structure`` carrying its
    concrete ``tranche_amounts`` and the derived ``revolving_share`` (the
    line's share of the charge -- the #687 tag other machinery reads), or an
    empty list when the basis's charge leaves no feasible split (the sweep
    FLOOR alone exceeds the charge) -- the caller records the refusal.

    Raises:
        ValueError: the structure's ``tranches`` spec is invalid
            (``property_structure._validate_tranche_spec``: unknown kind,
            overlapping kinds, ``min_amount``/``min_house_floor`` on a
            non-house tranche, ``deductible`` on a non-investment tranche,
            ``rate_type`` without a rate) -- validated HERE, before any
            point is enumerated, so an invalid template form is refused
            ONCE, as one named cell, never per-sweep-point (DP#32, issue
            #1075).
        ChargeLimitExceededError: the house sweep floor exceeds the charge,
            or the house range cannot fit inside ``_TRANCHE_SWEEP_CELL_CAP``
            cells even at the coarsest step -- refused loudly, naming the
            remedy (a declared ``min_house_floor`` narrowing the range),
            never silently dropping sweep points (DP#32).
    """
    from charge_limits import _CHARGE_TOLERANCE
    from property_structure import (
        _structure_label,
        _tranche_house_floor,
        _validate_tranche_spec,
    )
    prop = cfg.get('property', {})
    charge = prop.get('mortgage_balance', 0.0) + prop.get('margin_available', 0.0)
    by_kind = _validate_tranche_spec(structure)
    floor = _tranche_house_floor(by_kind, charge)
    if floor > charge + _CHARGE_TOLERANCE:
        return []
    label = _structure_label(structure)
    house_tranche = by_kind.get('house')
    # The sweep's cash-back facts (issue #1075, optimizer half): the
    # declared origination inflow's amount and condition, when the flow is
    # CONDITIONAL (carries ``min_house_amount``). Presence-based (DP#32):
    # no conditional cash-back -> both stay None -> every point carries
    # ``cash_back_credited`` None (nothing to credit, forgo, or gate) and
    # the report prints no note -- byte-identical to pre-#1075.
    cash_back_amount = None
    cash_back_threshold = None
    if house_tranche is None:
        # A structure with no house tranche has no house mortgage to sweep
        # -- house pinned at 0, the surplus split between investment and
        # line, exactly as before the house dimension existed.
        house_amounts = [0.0]
        anchor_threshold = None
    else:
        # The cash-back threshold the grid anchors on: the strictest of the
        # structure's declared ``min_amount`` and the declared origination
        # cash-back's ``min_house_amount`` (carried on the flow -- the
        # sweep's credit condition), when either lies inside the swept range.
        anchor_threshold = house_tranche.get('min_amount')
        for cf in cfg.get('cash_flows', []):
            condition = cf.get('min_house_amount')
            if condition is not None:
                cash_back_amount = cf['amount']
                cash_back_threshold = condition
                if anchor_threshold is None or condition > anchor_threshold:
                    anchor_threshold = condition
        house_amounts = _tranche_house_amounts(
            charge, floor, anchor_threshold, label)
    points = []
    for house in house_amounts:
        surplus = charge - house
        for fraction in _TRANCHE_SPLIT_FRACTIONS:
            investment = surplus * fraction
            line = surplus - investment
            point = dict(structure)
            point['tranche_amounts'] = {
                'house': house, 'investment': investment, 'line': line}
            point['revolving_share'] = (line / charge) if charge > 0 else 0.0
            # DP#32: presence-based, never a fabricated boolean -- a sweep
            # with no conditional cash-back carries None (nothing to credit
            # or forgo, nothing to gate). ``cash_back_amount`` and
            # ``cash_back_threshold`` are set TOGETHER (one flow carries
            # both), so a declared condition always has its threshold.
            if cash_back_amount is None:
                point['cash_back_credited'] = None
            else:
                point['cash_back_credited'] = (
                    house >= cash_back_threshold - 1e-6)
            point['cash_back_amount'] = cash_back_amount
            point['cash_back_threshold'] = cash_back_threshold
            points.append(point)
    return points


def _tranche_house_amounts(charge: float, floor: float,
                           threshold: Optional[float], label: str) -> List[float]:
    """The house amounts ONE 3-tranche sweep enumerates (issue #1075,
    optimizer half): from ``floor`` up to the ``charge`` in fixed
    ``_TRANCHE_HOUSE_STEPS`` increments, with the charge always included as
    the top and the cash-back ``threshold`` (when it lies inside the range)
    included as an anchor -- the boundary where the incentive flips is
    exactly what this sweep exists to price, so it must be evaluated, not
    merely straddled. The step coarsens (25k -> 50k -> 100k) while the
    house count x split count would exceed ``_TRANCHE_SWEEP_CELL_CAP``; a
    range that still cannot fit refuses loudly (DP#32 -- never silently
    drop sweep points, and never hand the user a surprise 30-minute sweep).
    """
    from charge_limits import _CHARGE_TOLERANCE
    split_count = len(_TRANCHE_SPLIT_FRACTIONS)
    for step in _TRANCHE_HOUSE_STEPS:
        amounts = {floor}
        h = floor
        while h <= charge - _CHARGE_TOLERANCE:
            amounts.add(round(h))
            h += step
        if threshold is not None and floor - _CHARGE_TOLERANCE <= threshold <= charge:
            amounts.add(threshold)
        amounts.add(charge)
        amounts = sorted(amounts)
        if len(amounts) * split_count <= _TRANCHE_SWEEP_CELL_CAP:
            return amounts
    raise ChargeLimitExceededError(
        f"structure {label!r}: its house sweep range of "
        f"${floor:,.0f}..${charge:,.0f} cannot fit inside the "
        f"{_TRANCHE_SWEEP_CELL_CAP}-cell sweep cap even at the coarsest "
        f"step -- declare a min_house_floor nearer the charge (or a smaller "
        f"charge) to narrow the range, or the sweep would silently drop "
        f"candidate splits (issue #1075)."
    )


# Issue #1075 (optimizer half): the sweep's fixed axes -- the house-amount
# steps (coarsened while the cell product exceeds the cap) and the
# investment/line split ladder (10% steps, the finer grid replacing the old
# 5-point 25% ladder), and the per-structure cell cap that keeps the
# optimizer fast (house grid x split grid).
_TRANCHE_HOUSE_STEPS = (25_000, 50_000, 100_000)
_TRANCHE_SPLIT_FRACTIONS = tuple(i / 10 for i in range(11))
_TRANCHE_SWEEP_CELL_CAP = 150


def _compose_structure_cell(cfg: Dict, basis: Dict, structure: Dict) -> List[Dict]:
    """Compose the (refinance option, structure) cell(s) -- refinance FIRST,
    then the structure split (#845). See ``structure_refinance_cells``.

    Returns a LIST (the #687 share form composes ONE cell; a tranches-
    declared structure composes one cell PER sweep point).

    A cash-out of 0 takes NO overlay at all and keeps ``apply_structure_
    overlay``'s existing split of the current charge, byte-for-byte as before
    this fix: at cash-out $0 there is no surplus to source, so the sourcing
    question this PR adds does not arise and must not perturb the answer.

    Issue #1075: a sweep point carrying ``tranche_amounts`` is applied by the
    tranche machinery (``property_structure._apply_tranched_structure`` via
    ``apply_structure_overlay``) against the basis's post-refinance charge --
    the amounts ARE the drawn/room position, so the share-form sourcing
    re-split does not apply (see ``apply_sourcing_overlay``'s routing
    comment). The basis is still applied first (for a cash-out basis, the
    refinance grows the charge and books the surplus the sweep's investment
    tranche represents).
    """
    cells = []
    if structure.get('tranches') is not None and structure.get('tranche_amounts') is None:
        # The template form: expand into the sweep points for this basis.
        try:
            if basis['cash_out'] > 0:
                cfg_basis = build_overlay_config(cfg, _candidate_overlay(cfg, basis))
            else:
                cfg_basis = cfg
            points = _tranche_sweep_points(cfg_basis, structure)
        except (ChargeLimitExceededError, MissingRefinanceAmortizationError,
                ValueError) as exc:
            # ValueError LAST: ``ChargeLimitExceededError``/``MissingRefinance
            # AmortizationError`` subclass it, so the typed refusals win, and
            # the catch-all turns ``_validate_tranche_spec``'s invalid-spec
            # ValueError (issue #1075: unknown/overlapping kinds, min_amount on
            # a non-house tranche, deductible on a non-investment tranche,
            # rate_type without rate, unpriced line) into the named refusal
            # cell, never a crash (DP#32).
            return [{'basis': basis, 'structure': structure, 'cfg': None,
                     'refusal': f"{type(exc).__name__}: {exc}"}]
        if not points:
            return [{'basis': basis, 'structure': structure, 'cfg': None,
                     'refusal': "ChargeLimitExceededError: the house tranche's "
                                "sweep floor (the declared min_house_floor, "
                                "defaulting to 60% of the charge) exceeds this "
                                "basis's registered charge -- no 3-tranche "
                                "split exists to sweep (issue #1075)."}]
        for point in points:
            cells.extend(_compose_structure_cell(cfg, basis, point))
        return cells

    cell = {'basis': basis, 'structure': structure, 'cfg': None, 'refusal': None,
            'charge_split': None}
    try:
        if structure.get('tranche_amounts') is not None:
            # Issue #1075 sweep point: apply the basis (the refinance, so the
            # charge the amounts partition is the basis's charge), then the
            # tranche amounts directly.
            if basis['cash_out'] > 0:
                cfg_basis = build_overlay_config(cfg, _candidate_overlay(cfg, basis))
            else:
                cfg_basis = cfg
            cell['cfg'] = _apply_structure_scenario(cfg_basis, structure)
            # Issue #1075 (optimizer half): a CONDITIONAL origination
            # cash-back (the flow carries its ``min_house_amount`` -- see
            # input_contract.py) is withheld when this point's house tranche
            # is below the threshold. The sweep point's own
            # ``cash_back_credited`` flag -- computed by
            # ``_tranche_sweep_points`` from the SAME threshold -- is the
            # single source of truth, so the verdict the report prints and
            # the config the engine was scored at cannot disagree (DP#9). A
            # flow with no condition is never touched (byte-identical for
            # the unconditional and pre-#1075 paths); ``cell['cfg']`` is a
            # fresh deep copy, so stripping is local to this cell.
            if structure.get('cash_back_credited') is False:
                cell['cfg']['cash_flows'] = [
                    cf for cf in cell['cfg']['cash_flows']
                    if cf.get('min_house_amount') is None]
        elif basis['cash_out'] > 0:
            cfg_basis = build_overlay_config(cfg, _candidate_overlay(cfg, basis))
            cell['cfg'] = _apply_sourcing_scenario(cfg_basis, structure)
            # Issue #897: AFTER the overlay, so the two OSFI B-20 ceilings keep
            # their own, more precise refusals (a share over the 65% revolving
            # cap is refused for THAT reason, not for the charge arithmetic this
            # check polices) -- and so the check runs on exactly the property the
            # overlay read. ``.get`` for the same reason as the branch below
            # (Cite on #909): a property-less contract must refuse by name, not
            # raise KeyError out of the whole cross.
            basis_prop = cfg_basis.get('property', {})
            _refuse_if_the_split_cannot_carry_the_debt(basis_prop, structure)
            cell['charge_split'] = _charge_split_record(
                basis_prop, structure, cell['cfg'].get('property', {}))
        else:
            cell['cfg'] = _apply_structure_scenario(cfg, structure)
            # ``.get``, like every other reader of the property block here: a
            # household that declares no property has no ``property`` key at
            # all (#663/DP#32), and the cross must compose (or refuse by name)
            # rather than raise KeyError out of an exploration (Cite on #909).
            prop_cfg = cfg.get('property', {})
            _refuse_if_the_split_cannot_carry_the_debt(prop_cfg, structure)
            cell['charge_split'] = _charge_split_record(
                prop_cfg, structure, cell['cfg'].get('property', {}))
    except (ChargeLimitExceededError, MissingRefinanceAmortizationError,
            ValueError) as exc:
        # ValueError LAST: the typed refusals first (they subclass ValueError),
        # then the catch-all for ``_validate_tranche_spec``'s invalid-spec
        # ValueError -- a tranches-declared structure the engine would not
        # simulate is NAMED and explained in the refusal cell, never allowed
        # to crash the ranking (DP#32, issue #1075).
        cell['cfg'] = None
        cell['charge_split'] = None
        cell['refusal'] = f"{type(exc).__name__}: {exc}"
    return [cell]


def _refuse_if_the_split_cannot_carry_the_debt(property_cfg: Dict,
                                              structure: Dict) -> None:
    """Issue #897: the traversal's charge check, before any run starts.

    The structure's declared ``revolving_share`` divides the post-refinance
    charge into a revolving line (``share x charge`` -- the declaration,
    untouched) and an amortizing mortgage (the complement). Whatever debt this
    candidate must carry on the amortizing side has to fit that complement;
    otherwise the pair sums past the charge and the simulation dies on
    ``total_secured_debt_within_charge_limit`` -- which is exactly what used to
    happen on the repository's reference contract, at the first candidate.

    The debt the amortizing side must carry is the overlay's own rule, read
    from the same arithmetic the overlay will write with (DP#9 -- this is a
    check in front of the write, never a second, divergent formula):

      - the line can source the surplus only out of its UNDRAWN room,
        ``line - drawn_line`` (``margin_available`` is room; a declared drawn
        balance is booked separately by ``heloc_opening_balance``);
      - at a cash-out basis the surplus is sourced line-first, so the mortgage
        carries ``mortgage_balance - min(cash_out, room)``;
      - at cash-out $0 there is no surplus to source, so the mortgage carries
        the amortizing balance itself (``apply_structure_overlay``, #851).

    The drawn line is therefore never counted as amortizing debt -- an earlier
    draft added it and skipped a feasible structure for the drawn line's own
    dollars (Cite on #909).

    Raises:
        ChargeLimitExceededError: named, with the shortfall in dollars. The
            caller turns it into a refusal CELL, so the candidate is skipped by
            name and the rest of the cross is still scored (DP#32): never
            silently resized into a structure the contract did not ask for, and
            never left to abort the run later.
    """
    from property_structure import (
        charge_split, refuse_drawn_line_over_share, refuse_required_mortgage)

    share = structure.get('revolving_share')
    if share is None:
        return
    split = charge_split(property_cfg, structure)
    # The line first: a share smaller than what is already drawn makes the
    # room below NEGATIVE, and the mortgage arithmetic would then be measured
    # against a line that cannot exist (DP#32 -- the more specific refusal
    # names the real problem).
    refuse_drawn_line_over_share(structure, split)
    cash_out = property_cfg.get('cash_out')
    cash_out = 0.0 if cash_out is None else cash_out
    room = split['line'] - split['drawn_line']
    required_mortgage = split['drawn_mortgage'] - min(cash_out, room)
    refuse_required_mortgage(structure, split, required_mortgage)


def _charge_split_record(property_cfg: Dict, structure: Dict,
                         built_property: Dict) -> Optional[Dict]:
    """Issue #897: what this candidate's split ACTUALLY was, for the row.

    Six figures, so a reader can check that the split the optimizer chose is
    the split the contract asked for instead of inferring it from a total that
    happens to sit under the limit:

      - ``house_value`` and ``charge``: the budget the share divided;
      - ``declared_share``: what the structure asked for;
      - ``mortgage`` / ``line``: the allocation the rule produced --
        ``(1 - share) x charge`` and ``share x charge``, the mortgage the
        COMPLEMENT of the line, never a separately sized number;
      - ``realised_share``: the revolving side the built config actually
        carries -- undrawn room PLUS the drawn balance, both read off the
        config the engine will run -- over the charge. Equal to
        ``declared_share`` unless something resized the line, which is the one
        fault this record exists to make visible, because a silently shrunk
        line still satisfies ``mortgage + line <= charge``.

    ``None`` for a structure that declares no share (the identity case, DP#13).
    Tranche points (#1075) record their own amounts, which already ARE the
    allocation (``structure_tranche_amounts``).
    """
    from property_structure import charge_split

    share = structure.get('revolving_share')
    if share is None:
        return None
    split = charge_split(property_cfg, structure)
    room = built_property.get('margin_available')
    room = 0.0 if room is None else room
    drawn_line = built_property.get('heloc_opening_balance')
    drawn_line = 0.0 if drawn_line is None else drawn_line
    charge = split['charge']
    realised = ((room + drawn_line) / charge) if charge > 0 else 0.0
    return {
        'house_value': split['house_value'],
        'charge': charge,
        'declared_share': share,
        'mortgage': split['mortgage'],
        'line': split['line'],
        'realised_share': realised,
    }


def _sweep_mortgage_structure(cfg: Dict, input_path: str = "input.json",
                               objective: ObjectiveFunction = None,
                               cells: List[Dict] = None) -> List[Dict]:
    """Run the full optimizer once per (refinance option) x (mortgage
    structure) x (income scenario) cell -- issues #687/#845/#849.

    ``decisions.mortgage.structure_options[]`` exists so a household facing
    a genuinely irreversible structural choice at a refinance/renewal --
    the whole charge as a plain amortizing mortgage vs. the same amount
    flagged readvanceable vs. a smaller mortgage plus an undrawn revolving
    line -- can ask the tool to rank them, rather than hand-authoring one
    contract document per structure and diffing the outputs (the exact
    workaround this issue exists to end).

    Crossed with EVERY declared income scenario (``decisions.income[]``,
    #665) so the household can see whether the answer *changes* under job
    loss -- a structure that is optimal at full income and ruinous on EI is
    precisely what this composition must surface (DP#5: anchor decisions,
    overlay sensitivities; DP#22: the optimizer ranks, it doesn't choose).

    Issues #845/#849 -- the cross this used to refuse. Every structure used
    to be scored at the household's CURRENT charge, silently ignoring
    ``decisions.mortgage.refinance_options``. So the ranking of an
    IRREVERSIBLE, notary-day choice was computed at a leverage the report does
    not recommend, and structure A -- which at cash-out $0 has neither a line
    NOR an advance to source the surplus from -- was partly measured on
    "cannot execute this plan" rather than on "worse at equal leverage".

    Now each declared refinance option is applied FIRST (``build_overlay_
    config``: the charge grows to that option's cash-out), THEN the structure
    split (``apply_sourcing_overlay``), THEN the income overlay -- and the
    PRODUCT is ranked, every row tagged with the option it was scored at. A
    household that declares no refinance option keeps exactly the old single
    basis (``structure_refinance_bases``, DP#13).

    That composition is what makes #849's question -- "take the surplus as a
    cheaper amortizing ADVANCE, or draw it from the dearer but interest-only
    LINE?" -- rankable at last. At a FIXED registered charge, the tap is
    ``revolving_share``, not ``cash_out``: ``cash_out`` can say how much, never
    from where. ``revolving_share = 0`` sources the whole surplus as an
    advance; ``revolving_share >= cash_out/charge`` sources it all from the
    line; in between splits it. See ``apply_sourcing_overlay``.

    The old rationale for scoring at cash-out $0 -- "this compares SPLITS of
    the same charge, and sweeping LTV per structure would let every structure
    top itself back up and hide the difference" -- survives INSIDE each
    refinance option: the charge is fixed by the option, identically for every
    structure, and only the split moves. What it never justified was pinning
    that fixed charge to the CURRENT one while the report recommended another.

    Issue #735 FIXED the limitation this docstring used to record here:
    ``run_optimization`` no longer draws a declared revolving line in full
    at year 0 by default. Per structure, the draw-fraction candidates
    (``scenario_discovery._discover_draw_fraction_options``, gated on that
    STRUCTURE's own carved-out ``margin_available`` -- ``[0.0]`` alone for
    a structure with no revolving component at all, e.g. structure A) are
    swept, so a structure that carves out a line is ranked across the REAL
    trade-off: "keep the room undrawn as standby liquidity" all the way to
    "draw and invest the whole thing" -- not silently pinned to the latter.

    Returns the UNION of every (refinance option, structure, income scenario,
    draw fraction) combination's ranked results, each result tagged with
    ``structure_id``/``structure_label``/``structure_revolving_share``/
    ``structure_readvanceable``, ``income_scenario_id``/
    ``income_scenario_label`` (DP#8: reuses the same income-scenario
    tagging shape ``explore('income_scenario', ...)`` uses), AND
    ``structure_basis_id``/``structure_basis_label``/
    ``structure_basis_source``/``structure_basis_cash_out``/
    ``structure_basis_ltv`` (#845: the basis travels ON the row); the
    draw-fraction itself is on each row's own ``draw_fraction`` key
    (``run_optimization``'s own per-result tag).

    Args:
        cells: the composed cross (``structure_refinance_cells``). Defaults to
            computing it -- ``main`` passes its own so the report's refusal
            notice is read off the SAME cells that were scored (DP#9).
    """
    from scenario_discovery import discover_anchors, _discover_draw_fraction_options
    income_scenarios = discover_anchors(cfg)['income']
    if cells is None:
        cells = structure_refinance_cells(cfg)

    # Each (cell x income scenario) is an INDEPENDENT run_optimization fold;
    # enumerate them exactly as the serial nested loop did, run them across
    # cores (perf), and collect IN INPUT ORDER so the per-row tagging below and
    # the final sort are byte-identical to serial. ``_one_fold_per_income`` is
    # the ONE walk both income-crossing explorations use (DP#9).
    all_results: List[Dict] = []
    for cell in cells:
        # DP#32/#681: a refused cell is NOT scored and NOT silently dropped --
        # _print_structure_report names it and prints its reason, read off this
        # same list (DP#9).
        if cell['cfg'] is None:
            continue
        basis, structure = cell['basis'], cell['structure']
        cfg_structure = cell['cfg']
        if basis['cash_out'] > 0:
            # Issue #845/#849: on a CASH-OUT basis the draw is IMPLIED by the
            # sourcing split -- apply_sourcing_overlay already booked
            # min(cash_out, revolving) as the line's opening balance, and
            # optimizer.py invests `margin_available * draw_fraction +
            # cash_out`. Sweeping the fraction here would invest the same
            # borrowed dollar twice (see apply_sourcing_overlay's docstring).
            # The "keep the line undrawn" question is answered by the
            # structure's OWN share instead: a line larger than the surplus
            # keeps its residual room undrawn, and the cash-out $0 basis below
            # still sweeps the fraction exactly as #735 built it.
            draw_fraction_options = [0.0]
        elif structure.get('tranches') is not None:
            # Issue #1075: a tranches-declared structure's line AMOUNT is
            # already the swept variable (each sweep point carries its own
            # line), so the #735 draw-fraction ladder would re-ask the drawn/
            # undrawn question a second time at a different granularity and
            # multiply every point by 4 for no new information. The drawn/
            # undrawn status of the line is decided by the sweep point (and,
            # on a cash-out basis, by the year-0 lump-sum sourcing) -- not by
            # the fraction ladder. Pinned to [0.0].
            draw_fraction_options = [0.0]
        else:
            # issue #735: THIS structure's own carved-out margin_available
            # decides whether the draw-fraction question is even askable here
            # -- structure A (no revolving component) sweeps nothing extra;
            # structure C (a standing line) does.
            draw_fraction_options = _discover_draw_fraction_options(cfg_structure)
        def build_task(cfg_variant, inc, index):
            return {
                'label': (f"mortgage_structure #{index} basis {basis['id']}"
                          f" x structure {structure['id']} x income {inc['id']}"),
                'kwargs': {'draw_fraction_options': draw_fraction_options}}

        def tag(r, inc, _task):
            r['structure_id'] = structure['id']
            r['structure_label'] = structure['label']
            r['structure_revolving_share'] = structure.get('revolving_share')
            r['structure_readvanceable'] = structure.get('readvanceable')
            # Issue #897: the charge this candidate divided, and the split it
            # ACTUALLY built -- read off the same cell that was composed and
            # scored, so the recorded allocation cannot disagree with the
            # config the engine ran (DP#9).
            split = cell.get('charge_split')
            for key in ('house_value', 'charge', 'declared_share', 'mortgage',
                        'line', 'realised_share'):
                r[f'structure_{key}'] = None if split is None else split[key]
            # Issue #1075: the sweep point this row was scored at, carried ON
            # the row -- so the winning row's OWN tranche amounts are what the
            # report prints (DP#9: the printed optimal split cannot disagree
            # with the row that produced it) -- and the point's cash-back
            # verdict (whether the conditional origination cash-back was
            # credited under this house amount), which the report states
            # beside the split.
            r['structure_tranche_amounts'] = structure.get('tranche_amounts')
            r['structure_cash_back_amount'] = structure.get('cash_back_amount')
            r['structure_cash_back_threshold'] = structure.get('cash_back_threshold')
            r['structure_cash_back_credited'] = structure.get('cash_back_credited')
            r['income_scenario_id'] = inc['id']
            r['income_scenario_label'] = inc['label']
            # Issue #845: the refinance option -- and the leverage -- this
            # row was scored at, carried ON the row whose net_benefit is
            # reported, so the printed basis is read off the same rows and
            # cannot disagree with them (DP#9, #848's shape).
            r['structure_basis_id'] = basis['id']
            r['structure_basis_label'] = basis['label']
            r['structure_basis_source'] = basis['source']
            r['structure_basis_cash_out'] = basis['cash_out']
            r['structure_basis_ltv'] = basis['ltv']

        all_results.extend(
            _one_fold_per_income(cfg_structure, income_scenarios, input_path,
                                 objective, build_task, tag))

    # The union is ranked ONCE, here: ``_one_fold_per_income`` sorts its own
    # slice, and extending cell after cell would otherwise return the cells in
    # DECLARATION order with only their rows sorted (Cite on #909 -- readers
    # take ``results[0]`` as the winner). The helper keeps its sort for
    # ``_sweep_income_scenario``, whose union is the whole of its result.
    all_results.sort(key=lambda r: ranking_key(r, r.get('net_benefit', 0)), reverse=True)
    return all_results


# ═══════════════════════════════════════════════════════════════════════════
# Issue #1011: property-purchase FUNDING as a swept, ranked decision axis.
# ═══════════════════════════════════════════════════════════════════════════
#
# A dated property PURCHASE could be funded one fixed way (``purchase.
# financing``, #967) but not several -- "buy this home and let the engine
# choose how to fund it (all-cash vs. down-payment+mortgage at some LTV)" was
# not expressible; an author had to hand-build one contract variant per
# funding method and diff. ``purchase.funding_options`` (#1011) declares the
# candidate funding methods; the optimizer ENUMERATES them, re-optimises per
# candidate, and RANKS by the active objective (DP#22). The shape mirrors
# ``explore('mortgage_structure', ...)`` (#687): the declared options array is
# the trigger (DP#16), the sweep is a dedicated exploration (not a grid
# overlay dimension -- a per-property purchase decision does not fit the
# household-level grid), and every result row is tagged with the funding it
# was scored at so the printed basis cannot disagree with the numbers (DP#9).


def _sweep_property_funding(cfg: Dict, input_path: str = "input.json",
                            objective: ObjectiveFunction = None,
                            cells: Optional[List[Dict]] = None
                            ) -> List[Dict]:
    """Run the full optimizer once per (funding candidate x income scenario)
    cell -- issue #1011.

    ``properties[].purchase.funding_options`` exists so a household buying a
    mid-horizon property can ask the tool to RANK the ways to fund it -- all-
    cash from the portfolio vs. a down payment + originated mortgage at a
    declared LTV -- rather than hand-authoring one contract document per
    funding method and diffing the outputs (the exact ad-hoc, script-y
    workflow the contract-native design exists to end). The funding choice
    materially changes the answer (liquidation tax drag & lost compounding on
    a cash purchase vs. non-deductible mortgage interest on a financed one),
    so it belongs in the optimizer's search, not in the author's hand.

    Crossed with EVERY declared income scenario (``decisions.income[]``,
    #665) so the household can see whether the answer *changes* under job
    loss -- a funding choice that is optimal at full income and ruinous on EI
    is precisely what this composition must surface (DP#5: anchor decisions,
    overlay sensitivities; DP#22: the optimizer ranks, it doesn't choose).

    Each candidate funding is applied via ``property_structure.
    apply_property_funding_overlay`` (which rebuilds the property's
    ``purchase.financing`` block and ``net_equity``/``secured_share`` for the
    chosen method), THEN the income overlay -- and the PRODUCT is ranked,
    every row tagged with ``property_funding_id``/``property_funding_label``
    and ``income_scenario_id``/``income_scenario_label`` (DP#8: reuses the
    same income-scenario tagging shape ``explore('income_scenario', ...)``
    uses).

    Returns the UNION of every (funding, income scenario) cell's ranked
    results. When the household declares NO ``funding_options`` this is never
    called -- ``main`` gates it on a declaration, so the golden trajectory is
    byte-identical to #967/#696 (DP#32).

    Args:
        cells: the funding cells (``scenario_discovery.
            discover_property_funding_cells``). Defaults to computing them.
    """
    from scenario_discovery import discover_anchors, discover_property_funding_cells
    income_scenarios = discover_anchors(cfg)['income']
    if cells is None:
        cells = discover_property_funding_cells(cfg)

    # Each (cell x income scenario) is an INDEPENDENT run_optimization fold;
    # enumerate them exactly as the serial nested loop did, run them across
    # cores (perf), and collect IN INPUT ORDER so the per-row tagging below
    # and the final sort are byte-identical to serial.
    scenarios = []
    for cell in cells:
        cfg_funded = _apply_property_funding_scenario(cfg, cell['assignment'])
        for inc in income_scenarios:
            cfg_variant = _apply_income_scenario(cfg_funded, inc)
            scenarios.append((cell, inc, {
                'label': (f"property_funding #{len(scenarios)} {cell['id']}"
                          f" x income {inc['id']}"),
                'kwargs': dict(cfg=cfg_variant, input_path=input_path,
                               objective=objective)}))

    all_results: List[Dict] = []
    for (cell, inc, _payload), results in zip(
            scenarios, _map_scenarios([s[2] for s in scenarios])):
        for r in results:
            r['property_funding_id'] = cell['id']
            r['property_funding_label'] = cell['label']
            r['income_scenario_id'] = inc['id']
            r['income_scenario_label'] = inc['label']
        all_results.extend(results)

    all_results.sort(
        key=lambda r: ranking_key(r, r.get('objective_score', r.get('net_benefit', 0))),
        reverse=True)
    return all_results


def _apply_property_funding_scenario(cfg: Dict, assignment: Dict[str, Dict]) -> Dict:
    """DP#18: overlay ONE candidate funding assignment onto ``cfg`` --
    returns a MODIFIED COPY, never replaces the base outright (issue #1011).

    ``assignment`` is one cell's ``assignment`` from
    ``scenario_discovery.discover_property_funding_cells`` -- delegates the
    financing-block rebuild + net_equity/secured_share recompute to
    ``property_structure.apply_property_funding_overlay`` (DP#9: one
    mechanism, not one per caller).
    """
    from property_structure import apply_property_funding_overlay
    return apply_property_funding_overlay(cfg, assignment)


def _sweep_borrow_to_invest(cfg: Dict, input_path: str = "input.json",
                             objective: ObjectiveFunction = None
                             ) -> List[Dict]:
    """Run the full optimizer once per (borrow-to-invest amount rung x income
    scenario) cell -- issue #1036.

    ``decisions.borrow_to_invest`` exists so a mortgage-free household (or any
    household with a declared HELOC) can ask the tool to RANK drawing $X
    against home equity and investing it in non-reg -- a one-shot, non-
    readvanceable leverage decision independent of any mortgage -- rather than
    hand-authoring one contract document per draw amount and diffing the
    outputs. The amount ladder is the declared options array; the optimizer
    also runs the implicit amount=0 (no-draw) baseline so 'do nothing' is
    always the frame of reference (DP#33: a declaration is a lens, not a
    blindfold -- the sweep is not replaced by the declared set, it is
    annotated by it).

    The draw reuses the year-0 margin-draw machinery already built for the
    ``draw_fraction`` axis: each declared amount becomes a
    ``draw_fraction = amount / margin_available`` rung, and ``run_optimization``
    books ``lump_sum = margin_available * draw_fraction`` via
    ``initial_state_for_run`` -> ``heloc_balance``, invests it in non-reg, and
    the existing ``apply_margin_heloc_interest`` + ``sm_interest`` Leg 3 price
    the interest and deduct it under ITA s.20(1)(c) (traced 100% investment --
    a borrow-to-invest draw has no personal portion). No readvanceable
    facility is required: a mortgage-free household with a HELOC gets a
    leveraged trajectory without any SM readvance.

    Crossed with EVERY declared income scenario (``decisions.income[]``,
    #665) so the household can see whether the answer *changes* under job
    loss -- a leverage choice that is optimal at full income and ruinous on
    EI is precisely what this composition must surface (DP#5: anchor
    decisions, overlay sensitivities; DP#22: the optimizer ranks, it doesn't
    choose).

    Returns the UNION of every (amount rung, income scenario) cell's ranked
    results, each tagged with ``borrow_to_invest_id``/``borrow_to_invest_label``
    /``borrow_to_invest_amount`` and ``income_scenario_id``/
    ``income_scenario_label``. When the household declares NO
    ``borrow_to_invest`` this is never called -- ``main`` gates it on a
    declaration, so the golden trajectory is byte-identical (DP#32).
    """
    from scenario_discovery import discover_anchors
    options = list(cfg.get('borrow_to_invest_options', []))
    if not options:
        return []
    # D2 / #1081 / #1037: REFUSE borrow-to-invest under any regime where
    # outstanding HELOC debt distorts the ranking toward 'borrow the most and
    # die owing it', until the asset-liability coupling (#1037) and/or the
    # objective's debt-floor (#1081) land. The root cause is NOT
    # liquidate_to_target -- it is that `min_after_tax_estate` scores
    # `-net_estate`, and outstanding debt reduces net_estate 1:1, so 'borrow
    # the maximum and die owing it' ranks highest (proven dollar-exact: every
    # borrowed dollar left outstanding buys exactly one dollar of objective
    # score, terminal assets identical across rungs). #1068 (the #1065
    # insolvency floor) does NOT cover this: every net_estate here is positive,
    # so its branch never fires (verified by transplant). This refusal is at
    # the EXPLORATION INVOCATION point (not at load-time contract mapping) so
    # it sees the RESOLVED objective -- including a `--objective
    # min_after_tax_estate` CLI override, which a load-time check cannot catch
    # (the objective is resolved per-run, not per-document). Borrow-to-invest
    # stays available under the accumulation / wealth-maximising objectives
    # (e.g. the default max_net_benefit, max_after_tax_estate), never shipping
    # a ranked table that rewards dying in debt (DP#32: refuse loudly, never
    # silently wrong).
    _obj_name = getattr(objective, 'name', None)
    _liq = cfg.get('retirement', {}).get('liquidate_to_target') is True
    _d2_reasons = []
    if _obj_name == 'min_after_tax_estate':
        _d2_reasons.append(
            "the run is scored under min_after_tax_estate, which scores "
            "-net_estate; outstanding borrow-to-invest HELOC debt reduces "
            "net_estate dollar-for-dollar, so 'borrow the maximum and die "
            "owing it' ranks highest (the inverted incentive filed as "
            "#1081). This fires whether or not liquidate_to_target is set.")
    if _liq:
        _d2_reasons.append(
            "retirement.liquidate_to_target is true: the die-with-zero "
            "drawdown liquidates the borrowed non-reg pot to fund spending "
            "while the matching HELOC is never repaid in decumulation "
            "(apply_sm_unwind is gated on the SM sleeve, which this draw "
            "does not touch), so the household spends the borrowed proceeds "
            "and dies owing the HELOC (the unwind coupling is #1037).")
    if _d2_reasons:
        raise ValueError(
            "decisions.borrow_to_invest is declared but the run is scored "
            "under a regime where outstanding borrow-to-invest debt distorts "
            "the ranking toward 'borrow the most and die owing it'. Refusing "
            "rather than shipping that table (DP#32). Reason(s):\n  - "
            + "\n  - ".join(_d2_reasons)
            + "\n\nborrow-to-invest remains available under the accumulation "
            "/ wealth-maximising objectives (e.g. max_net_benefit, "
            "max_after_tax_estate). Track #1081 (the min_after_tax_estate debt "
            "floor) and #1037 (the asset-liability unwind coupling) for when "
            "this refusal can lift.")
    margin_available = cfg.get('property', {}).get('margin_available', 0)
    income_scenarios = discover_anchors(cfg)['income']
    # The amount ladder: the implicit no-draw baseline + one rung per declared
    # option. The baseline is the frame of reference every draw is read
    # against (DP#33); without it, a declared $50k draw that beats a $100k draw
    # would also silently beat 'do nothing', and the household would never see
    # that the better answer was to not borrow at all.
    cells = [{'id': 'no_draw', 'label': 'No draw (baseline)',
              'amount': 0.0, 'draw_fraction': 0.0}]
    for opt in options:
        cells.append({
            'id': opt['id'], 'label': opt['label'],
            'amount': opt['amount'],
            'draw_fraction': opt['amount'] / margin_available,
            # Issue #1040: hold_draw=true opts this rung's draw OUT of the
            # RRSP-refund HELOC paydown sweep. Carried on the cell so the
            # per-cell cfg_variant below can set the engine-facing flag.
            'hold_draw': opt.get('hold_draw', False),
        })

    scenarios = []
    for cell in cells:
        for inc in income_scenarios:
            cfg_variant = _apply_income_scenario(cfg, inc)
            # D3 / #1036: honour target_account=non_reg. fill_room
            # (strategy.py) is a registered-first waterfall, so by default a
            # borrow-to-invest draw would land ~75% in RRSP/TFSA -- the exact
            # s.18(11) landing the schema refuses. Reuse the EXISTING
            # borrowed-money-to-deductible-non-reg mechanism
            # (property.refinance_advance_deductible_non_reg -> fill_room's
            # deductible_non_reg_first) to front-load the WHOLE draw into
            # non_reg before the registered waterfall runs, so the declared
            # target_account is actually executed (DP#32: a declared decision
            # the engine does not execute is the defect class this PR closes).
            # The no-draw baseline (amount=0) sets 0 -- a no-op (there is no
            # lump_sum to route). This is the ONE place borrow-to-invest
            # diverges from a plain draw_fraction sweep.
            # N1: ADD to any declared #792 refinance advance split rather than
            # clobbering it -- a declared household decision must not be
            # silently overwritten (DP#32). fill_room caps deductible_non_reg_
            # first at the year-0 lump sum, and this exploration's lump sum is
            # the borrow-to-invest draw (no refinance cash-out here), so the
            # additive value still routes the whole draw to non_reg; the
            # declared #792 split is preserved (added to), not discarded.
            existing_split = cfg_variant['property'].get('refinance_advance_deductible_non_reg')
            if existing_split is None:
                existing_split = 0
            cfg_variant['property']['refinance_advance_deductible_non_reg'] = existing_split + cell['amount']
            # Issue #1040: a hold_draw option books its draw through the same
            # initial_state_for_run -> heloc_balance machinery, but opts OUT
            # of the rrsp_refund_heloc_paydown sweep: set the engine-facing
            # flag this cell's runs read (property.borrow_to_invest_hold_draw
            # -> SimulationConfig.hold_borrow_to_invest_draw -> the paydown
            # rule). The no-draw baseline and non-hold-draw rungs never set
            # it -- absent stays False, the pre-#1040 sweep behaviour,
            # byte-identical (DP#18: the decision modifies a key the engine
            # actually reads; DP#32: absence is the fallback).
            if cell.get('hold_draw'):
                cfg_variant['property']['borrow_to_invest_hold_draw'] = True
            scenarios.append((cell, inc, {
                'label': (f"borrow_to_invest #{len(scenarios)} {cell['id']}"
                          f" x income {inc['id']}"),
                'kwargs': dict(cfg=cfg_variant, input_path=input_path,
                               objective=objective,
                               draw_fraction_options=[cell['draw_fraction']])}))

    all_results: List[Dict] = []
    for (cell, inc, _payload), results in zip(
            scenarios, _map_scenarios([s[2] for s in scenarios])):
        for r in results:
            r['borrow_to_invest_id'] = cell['id']
            r['borrow_to_invest_label'] = cell['label']
            r['borrow_to_invest_amount'] = cell['amount']
            r['income_scenario_id'] = inc['id']
            r['income_scenario_label'] = inc['label']
        all_results.extend(results)

    all_results.sort(
        key=lambda r: ranking_key(r, r.get('objective_score', r.get('net_benefit', 0))),
        reverse=True)
    return all_results


# Issue #232: the one exploration surface of this module. ``explore(dimension,
# cfg)`` routes to the dimension's candidate sweep, hands every candidate to
# the ranking core (``run_optimization`` -- the ``_sweep_*`` folds below are
# all sweeps of it), and returns the RANKED rows. The seam returns
# data and never prints; report rendering belongs to the caller (slice 3 moved
# the dimension ``_print_*`` reports into ``output_plugins.py``). The dimension is a
# small closed set of strings (DP#8: data, not a class hierarchy), validated
# loudly rather than defaulted (DP#32: an unknown dimension refused, never a
# silently empty ranking).
EXPLORE_DIMENSIONS = frozenset({
    'ltv',
    'income_scenario',
    'mortgage_structure',
    'property_funding',
    'borrow_to_invest',
})


_EXPLORE_DISPATCH = {
    'ltv': _sweep_ltv,
    'income_scenario': _sweep_income_scenario,
    'mortgage_structure': _sweep_mortgage_structure,
    'property_funding': _sweep_property_funding,
    'borrow_to_invest': _sweep_borrow_to_invest,
}


def explore(dimension: str, cfg: Dict, input_path: str = "input.json",
            objective: ObjectiveFunction = None, **kwargs) -> List[Dict]:
    """Run ONE exploration dimension and return its ranked scenario rows.

    The single public exploration seam of this module (issue #232): it
    dispatches to the dimension's candidate sweep, which folds the ranking
    core (``run_optimization``) over each candidate and sorts by the active
    objective's score. Whatever the sweep would return, ``explore`` returns
    unchanged -- same rows, same order, same keys, no added or dropped
    columns, nothing printed. The caller renders; the seam only ranks.

    Args:
        dimension: one of ``EXPLORE_DIMENSIONS`` --

            - ``'ltv'`` -- refinance-candidate sweep; forwarded kwargs
              include ``ltv_steps``.
            - ``'income_scenario'`` -- declared income-scenario sweep;
              forwarded kwargs include ``ltv_max``.
            - ``'mortgage_structure'`` -- (refinance option x structure
              x income scenario) cross; forwarded kwargs include
              ``cells``.
            - ``'property_funding'`` -- (funding option x income
              scenario) cross; forwarded kwargs include ``cells``.
            - ``'borrow_to_invest'`` -- borrow-to-invest amount-rung
              sweep.

        cfg: configuration dict (``input_contract.load_and_map`` output).
        input_path: forwarded to the sweep (``run_optimization`` takes it
            for its legacy path; the new-format path ignores it).
        objective: ObjectiveFunction the ranking is scored on (default:
            ``MAX_NET_BENEFIT``).
        **kwargs: dimension-specific options, forwarded unchanged.

    Returns:
        The dimension's ranked rows -- the sweep's rows unchanged
        (identical rankings is the slice-2 contract;
        ``tests/test_explore_seam.py`` pins the per-dimension shapes).

    Raises:
        ValueError: ``dimension`` is not in ``EXPLORE_DIMENSIONS`` (DP#32:
            refuse loudly, never return an empty ranking that looks clean).
    """
    if dimension not in EXPLORE_DIMENSIONS:
        known = ', '.join(sorted(EXPLORE_DIMENSIONS))
        raise ValueError(
            f"unknown exploration dimension {dimension!r}; known dimensions: "
            f"{known} (issue #232 explore())")
    return _EXPLORE_DISPATCH[dimension](
        cfg, input_path=input_path, objective=objective, **kwargs)


def _run_and_print_runway_sweep(cfg: Dict, input_path: str, ltv_max: float,
                                objective: ObjectiveFunction = None) -> List:
    """Run the shock-date sweep (issue #758 hard part #5) and print the curve.

    The shock date is the swept dimension: the household's ONE authored
    ``decisions.income[]`` shock scenario, re-run with its dated segments
    shifted to begin now, +12 months, and +24 months. Returns the curve
    (also surfaced in JSON via the caller). Prints nothing and returns []
    when the household authored no dated shock -- there is nothing to sweep,
    and a silent empty table is the only honest thing to show.
    """
    from scenario_discovery import discover_anchors
    income_scenarios = discover_anchors(cfg)['income']
    shock = None
    for s in income_scenarios:
        if s['primary_segments'] or s['spouse_segments']:
            shock = s
            break
    if shock is None:
        return []
    all_segs = list(shock['primary_segments']) + list(shock['spouse_segments'])
    original = min(_date.fromisoformat(seg['from']) for seg in all_segs)
    shock_dates = [original,
                  _date(original.year + 1, original.month, original.day),
                  _date(original.year + 2, original.month, original.day)]
    curve = run_runway_sweep(cfg, shock_dates, input_path=input_path,
                             ltv_max=ltv_max, objective=objective)
    # shock was found above, so run_runway_sweep returns one point per
    # shock_date (never [] here); print the curve.
    print(f"{'=' * 120}")
    print(f"  📈  RUNWAY vs SHOCK DATE (issue #758) -- the curve, not a point")
    print(f"{'=' * 120}")
    print(f"  The same household has different runway for a shock now vs in a year:")
    print(f"  assets grow, debts amortize, an obligation may end. ~N mo is a labelled")
    print(f"  interpolation; [lo-hi] is the structural bracket.\n")
    print(f"  {'Shock date':<14} {'Runway':<24} {'Bracket':<18} {'Stress begins':>14}")
    print(f"  {'-' * 76}")
    from runway import format_curve_point
    for p in curve:
        runway_txt, bracket_txt = format_curve_point(p)
        stress = p.stress_begins_months
        stress_txt = f"~{stress:.0f} mo" if stress is not None else "-"
        print(f"  {p.shock_date.isoformat():<14} {runway_txt:<24} {bracket_txt:<18} {stress_txt:>14}")
    print()
    return curve


def _record_runway_sweep(args, cfg: Dict, input_path: str, ltv_max: float,
                         objective: ObjectiveFunction = None) -> List:
    """Issue #758: run the shock-date sweep when ``--runway-sweep`` is set,
    print it, and record the curve onto ``cfg['assumptions']['runway_sweep']``
    so the JSON report can emit it. Returns ``[]`` when the flag is unset or
    no shock was authored. Extracted from ``main`` so the opt-in branch is
    unit-testable without driving the whole CLI (main is not unit-tested
    end-to-end; this helper is)."""
    if not getattr(args, 'runway_sweep', False):
        return []
    curve = _run_and_print_runway_sweep(cfg, input_path, ltv_max, objective=objective)
    # One spelling, every surface (DP#9/DP#32): RunwayCurvePoint.to_dict.
    cfg.setdefault('assumptions', {})['runway_sweep'] = [
        p.to_dict() for p in curve]
    return curve


def run_optimization(cfg: Dict, input_path: str = "input.json",
                     objective: ObjectiveFunction = None,
                     overlay: ScenarioOverlay = None,
                     draw_fraction_options: List[float] = None,
                     include_year_by_year: bool = True) -> List[Dict]:
    """Run full optimization using the modular engines.

    Reads input.json config, discovers strategies, runs simulations,
    and returns ranked results.

    Args:
        cfg: Configuration dict (from input.json)
        input_path: Path to input.json
        objective: ObjectiveFunction for scoring (default: MAX_NET_BENEFIT).
                   Per DP#22, the user picks the objective; the optimizer ranks.
        overlay: Optional ScenarioOverlay. When provided (issue #259), the
                 scenario config is built through the authoritative
                 ``build_overlay_config`` / ``apply_overlay`` path — the SAME
                 machinery ``simulate.py`` uses — so a refinance cash-out is
                 recorded as debt exactly once and its proceeds invested. When
                 ``None``, ``cfg`` is used as-is (legacy behaviour).
        draw_fraction_options: issue #735 -- candidate fractions of
                 margin_available to draw and invest at year 0 (e.g.
                 [0.0, 0.25, 0.5, 1.0]). Defaults to ``[0.0]`` (undrawn, NOT
                 a sweep) -- this is the hot path most of the test suite and
                 every non-structure caller runs through, and multiplying
                 every one of them by 4 candidates by default would be an
                 unasked-for, unbounded slowdown (DP#31: the search
                 dimension is a caller's CHOICE). ``run_mortgage_structure_
                 exploration`` below is the caller that actually asks the
                 draw-fraction question, per-structure.

    The returned dicts always carry ``year_by_year`` (issue #248), which the
    JSONL session logger (issue #239) persists via ``--save-session``.
    When ``include_year_by_year`` is False (issue #1058), each dict's
    ``year_by_year`` key is an empty list — score-only callers that never
    read the series skip ~77k ``asdict`` calls per run.  DP#13: the default
    (True) preserves existing behaviour; the flag is explicit opt-in.
    """
    if draw_fraction_options is None:
        draw_fraction_options = [0.0]
    # DP#22: default to MAX_NET_BENEFIT for backward compatibility
    if objective is None:
        objective = MAX_NET_BENEFIT

    # issue #259: route scenario construction through the one authoritative path.
    if overlay is not None:
        cfg = build_overlay_config(cfg, overlay)

    brackets = default_tax_provider().get_combined_brackets()
    use_new_format = 'family' in cfg and 'members' in cfg.get('family', {})

    if use_new_format:
        # ── New input.json format ──
        # Use from_dict to capture any LTV-level modifications
        config = SimulationConfig.from_dict(cfg)
        primary = config.member_by_role('primary', {})  # #699 seam
        spouse_mem = config.member_by_role('spouse', {})
        income = primary.get('gross_income', 0)  # DP#13: personal data, not a default
        spouse_income = spouse_mem.get('gross_income', 0)

        # Discover strategies from rules (DP#6)
        # Issue #1000: populate declared FHSA room so discover_strategies can
        # gate FHSA-enabled variants on it (DP#14 -- declared room that
        # activates the store must reach the allocation SEARCH, not just the
        # engine). Mirrors scenario_discovery._build_family_state: a missing
        # fhsa_first_time_buyer_since means never eligible, so room is zeroed
        # and no FHSA variants are generated. The lifetime default is the
        # Canada package figure (_canada_fhsa_limits), the SAME source
        # SimState.initial uses when fhsa_lifetime_limit is absent -- so the
        # gate's `fhsa_lifetime_remaining > 0` agrees with the store the
        # engine actually builds.
        fhsa_room_declared = primary.get('fhsa_room_accumulated', 0)
        fhsa_lifetime_declared = primary.get('fhsa_lifetime_limit')
        if primary.get('fhsa_first_time_buyer_since') is None:
            fhsa_room_declared = 0
            fhsa_lifetime_declared = 0
        if fhsa_lifetime_declared is None:
            # engine default when the contract omits the lifetime cap
            from canada_state_accessors import _canada_fhsa_limits
            fhsa_lifetime_declared = _canada_fhsa_limits()[2] if fhsa_room_declared > 0 else 0
        state = FamilyState(
            primary_income=income,
            spouse_income=spouse_income,
            primary_marginal_rate=marginal_rate(income, brackets),
            spouse_marginal_rate=marginal_rate(spouse_income, brackets) if spouse_income > 0 else 0,
            primary_rrsp_room=primary.get('rrsp_room_accumulated', 0),
            spouse_rrsp_room=spouse_mem.get('rrsp_room_accumulated', 0),
            primary_tfsa_room=primary.get('tfsa_room_accumulated', 0),
            spouse_tfsa_room=spouse_mem.get('tfsa_room_accumulated', 0),
            has_spouse=bool(spouse_mem),
            fhsa_room=fhsa_room_declared,
            fhsa_lifetime_remaining=fhsa_lifetime_declared,
        )
        # Extract financial assumptions from config (issue #23: no hardcoded defaults)
        # Issue #677: this used to read cfg['property']['mortgage_rate'] as a
        # stand-in for the HELOC's own rate -- understating the after-tax SM
        # cost by however much the two rates differ, in every scenario this
        # optimizer's own ranking path scores, for the common shape of a
        # cheap legacy fixed mortgage alongside a floating HELOC. Resolved
        # via the one canonical helper instead (config_access.
        # resolve_heloc_rate): the household's OWN declared property.
        # heloc_rate wins outright; default=0.0 only matters when this
        # household has no readvanceable facility at all, in which case the
        # has_readvanceable_facility() filter below strips any
        # readvance_priority result out of `discovered` unconditionally --
        # the value is computed and discarded, never surfaced (#663).
        opt_heloc_rate = resolve_heloc_rate(cfg, default=0.0)
        opt_investment_return = resolve_return_rate(cfg)
        # issue #663: discover_strategies() reads mortgage_cfg['heloc_readvance']
        # directly (a flat key -- see its docstring / countries/canada/
        # strategies.py). Passing the full cfg here (rather than
        # cfg['property']) meant that lookup always missed (heloc_readvance
        # lives under cfg['property']['heloc_readvance'], never at cfg's top
        # level), so readvance_priority was NEVER discovered via this path --
        # for any household, with or without a real HELOC. Fixed so the
        # "refuse to rank when unavailable" gate below is meaningful: a
        # household that DOES have a profitable readvanceable facility must
        # actually see it ranked, not silently miss it via a shape mismatch.
        # issue #713: the household's OWN authored strategies
        # (decisions.contribution_strategy[] -> cfg['strategies']) enter the
        # search space here. Absent => None => discover_strategies keeps its
        # discovered defaults (DP#13: a default is a fallback for absent input,
        # never a way to coerce a supplied one). Before this, the parameter
        # existed, the contract had the data, and NOTHING connected them: a
        # user who wrote down three strategies got back a ranking of the
        # engine's two built-in ones.
        discovered = discover_strategies(
            state, cfg.get('property', {}),
            investment_return=opt_investment_return,
            heloc_rate=opt_heloc_rate,
            custom_strategies=cfg.get('strategies'),
        )
        # issue #663/DP#32: hard-gate readvanceable/Smith-Manoeuvre strategies
        # on the explicit has_readvanceable_facility() predicate, not just the
        # heloc_readvance flag threaded through discover_strategies above.
        # Refuses to rank a strategy this household structurally cannot
        # execute even if heloc_readvance were ever set without a matching
        # facility (a data inconsistency) -- never silently scored, never
        # swallowed to -inf inside the simulation.
        if not has_readvanceable_facility(cfg):
            discovered = {
                name: strat for name, strat in discovered.items()
                if not strat.prioritize_readvanceable
            }

        # Build rate path from config
        rate_path = build_rate_path(
            name="Current variable",
            initial_rate=config.mortgage_rate,
            term_years=config.projection_years,
            rate_type='variable',
            renewal_rates=[config.mortgage_rate],
        )

        # issue #257: invested lump sum = HELOC draw (pre-existing undrawn margin)
        # + cash-out proceeds. margin_available is NOT inflated by cash_out, so the
        # cash-out is sourced from config.cash_out (set by apply_overlay /
        # run_at_each_ltv). This keeps invested capital == total new debt, each
        # borrowed dollar counted exactly once.
        cashout = config.cash_out

        # issue #735: what fraction of margin_available is actually drawn
        # and invested at year 0 is a DECISION, not a constant -- the
        # ``draw_fraction_options`` PARAMETER (default [0.0], undrawn, see
        # this function's docstring) decides whether this run explores that
        # trade-off at all; this call site never re-derives its own sweep
        # from ``cfg``, so a caller that did not ask for the sweep does not
        # silently get 4x the simulation runs.
        results = []
        for name, strategy in discovered.items():
            use_readvanceable = strategy.prioritize_readvanceable
            deduct_later = strategy.deduct_later
            for draw_fraction in draw_fraction_options:
                lump_sum = config.margin_available * draw_fraction + cashout
                # `name` (unsuffixed) is deliberately what's passed as
                # ``result['strategy']`` -- pass 2 below looks candidates up
                # in `discovered` BY this exact key (`discovered.get(winner
                # ['strategy'])`), so it must round-trip unchanged. The
                # draw-fraction dimension is distinguished by the separate
                # `draw_fraction` field, not by mangling the strategy name.
                result = evaluate_strategy_with_simulation(
                    name=name,
                    strategy=strategy,
                    config=config,
                    rate_path=rate_path,
                    use_readvanceable=use_readvanceable,
                    deduct_later=deduct_later,
                    lump_sum=lump_sum,
                    objective=objective,
                    include_year_by_year=include_year_by_year,
                )
                result['drawdown_order_id'] = 'configured'
                result['draw_fraction'] = draw_fraction
                results.append(result)

        # DP#22: sort by objective score, not hardcoded net_benefit
        results.sort(key=lambda r: ranking_key(r, r.get('objective_score', r.get('net_benefit', 0))), reverse=True)

        # ── Issue #618: decumulation search, pass 2 ──────────────────────
        # Pass 1 above only ever varies ACCUMULATION levers (rrsp_pct,
        # tfsa_pct, use_smith, deduct_later, ...) via discover_strategies();
        # `config.retirement_data['drawdown_order']` was a fixed input every
        # candidate shared. Two households that differ ONLY in withdrawal
        # order can differ by $500k+ in after-tax estate (#618) -- a signal
        # pass 1 cannot see no matter which objective scores it.
        #
        # Guarding the combinatorics: rather than a full cross-product
        # (N_accum accumulation strategies x N_drawdown orders -- here
        # ~3x4=12 simulation runs), this is a SECOND PASS over only the
        # winning accumulation strategy from pass 1: N_accum + (N_drawdown-1)
        # extra runs (~3+3=6). Growth is additive in the number of
        # decumulation candidates, not multiplicative in both dimensions.
        # Gated by discover_drawdown_orders (Issue #303's exact gating
        # pattern): a horizon that never reaches retirement gets back a
        # single 'configured' candidate and pass 2 costs nothing extra.
        from scenario_discovery import discover_drawdown_orders
        drawdown_candidates = discover_drawdown_orders(cfg)
        if results and len(drawdown_candidates) > 1:
            winner = results[0]
            winner_strategy = discovered.get(winner['strategy'])
            # DP#32: absence (key missing / None) falls back to the engine's
            # own default (simulation.py); an explicitly configured order
            # (including an unusual empty list) is not silently overridden.
            configured_order = (config.retirement_data or {}).get('drawdown_order')
            if configured_order is None:
                configured_order = ['tfsa', 'non_reg', 'rrsp']
            if winner_strategy is not None:
                for candidate in drawdown_candidates:
                    if candidate['order'] == configured_order:
                        # Already evaluated as `winner` in pass 1 -- the
                        # configured/default order IS this candidate.
                        continue
                    variant_retirement = dict(config.retirement_data or {})
                    variant_retirement['drawdown_order'] = candidate['order']
                    variant_config = replace(config, retirement_data=variant_retirement)
                    # issue #735: pass 2 varies ONLY decumulation order --
                    # it must reuse pass 1's winning ACCUMULATION decision,
                    # including how much of the facility that winner drew,
                    # not silently re-derive a different lump sum.
                    winner_draw_fraction = winner.get('draw_fraction', 0.0)
                    variant_result = evaluate_strategy_with_simulation(
                        name=f"{winner['strategy']} + {candidate['label']}",
                        strategy=winner_strategy,
                        config=variant_config,
                        rate_path=rate_path,
                        use_readvanceable=winner.get('readvanceable_mortgage', False),
                        deduct_later=winner.get('deduct_later', False),
                        lump_sum=config.margin_available * winner_draw_fraction + cashout,
                        objective=objective,
                        include_year_by_year=include_year_by_year,
                    )
                    variant_result['drawdown_order_id'] = candidate['id']
                    variant_result['draw_fraction'] = winner_draw_fraction
                    results.append(variant_result)

            results.sort(key=lambda r: ranking_key(r, r.get('objective_score', r.get('net_benefit', 0))), reverse=True)

        return results

    else:
        # ── Old format fallback ──
        strategies = generate_strategies(cfg)
        return [evaluate_strategy(s['name'], cfg, s) for s in strategies]


def simulated_deduct_timing(cfg: Dict, input_path: str = "input.json",
                            objective: ObjectiveFunction = None) -> Dict:
    """Compare deduct-now vs deduct-later using the *simulation* (issue #251).

    The simulation is the single source of truth for deduct-timing. Rather than
    a misleading standalone closed-form (which compared a one-year full-room
    deduction against a 10-year spread — apples to oranges), this runs the
    engine for each discovered strategy both ways (``deduct_later=False`` and
    ``deduct_later=True``), mirroring how ``simulate.py`` enumerates the
    ``deduct_later_options`` anchor. It reports the best of each bucket.

    Returns a dict with ``deduct_now`` / ``deduct_later`` objective scores
    (best in each bucket), the advantage of deducting later (later - now), and
    the representative strategy names, or ``None`` if the new input format /
    property data is unavailable.
    """
    from dataclasses import replace

    if objective is None:
        objective = MAX_NET_BENEFIT

    use_new_format = 'family' in cfg and 'members' in cfg.get('family', {})
    if not use_new_format:
        return None

    brackets = default_tax_provider().get_combined_brackets()
    config = SimulationConfig.from_dict(cfg)
    primary = config.member_by_role('primary', {})  # #699 seam
    spouse_mem = config.member_by_role('spouse', {})
    income = primary.get('gross_income', 0)
    spouse_income = spouse_mem.get('gross_income', 0)

    state = FamilyState(
        primary_income=income,
        spouse_income=spouse_income,
        primary_marginal_rate=marginal_rate(income, brackets),
        spouse_marginal_rate=marginal_rate(spouse_income, brackets) if spouse_income > 0 else 0,
        primary_rrsp_room=primary.get('rrsp_room_accumulated', 0),
        spouse_rrsp_room=spouse_mem.get('rrsp_room_accumulated', 0),
        primary_tfsa_room=primary.get('tfsa_room_accumulated', 0),
        spouse_tfsa_room=spouse_mem.get('tfsa_room_accumulated', 0),
        has_spouse=bool(spouse_mem),
    )
    # Issue #677: see run_optimization() -- the HELOC's own declared rate,
    # never the mortgage's, resolved via the one canonical helper.
    opt_heloc_rate = resolve_heloc_rate(cfg, default=0.0)
    opt_investment_return = resolve_return_rate(cfg)
    # issue #663: see run_optimization() -- mortgage_cfg must be the
    # property block, not the full cfg (discover_strategies reads
    # mortgage_cfg['heloc_readvance'] as a flat key).
    # issue #713: see run_optimization() -- the household's authored strategies
    # reach this search space too, or the two entry points would rank different
    # things from the same document.
    discovered = discover_strategies(
        state, cfg.get('property', {}),
        investment_return=opt_investment_return,
        heloc_rate=opt_heloc_rate,
        custom_strategies=cfg.get('strategies'),
    )
    # issue #663/DP#32: same hard gate as run_optimization() -- never rank a
    # readvanceable strategy this household has no facility for.
    if not has_readvanceable_facility(cfg):
        discovered = {
            name: strat for name, strat in discovered.items()
            if not strat.prioritize_readvanceable
        }
    if not discovered:
        return None

    rate_path = build_rate_path(
        name="Current variable",
        initial_rate=config.mortgage_rate,
        term_years=config.projection_years,
        rate_type='variable',
        renewal_rates=[config.mortgage_rate],
    )
    cashout = _cashout_for_ltv(cfg, max_refinance_ltv(cfg))
    # issue #735: undrawn by default, same fix as run_optimization/
    # GridOptimizer -- this A/B (deduct-now vs. deduct-later) comparison
    # does not itself sweep a draw-fraction dimension (it is not ranking
    # structures, only comparing two deduction TIMINGS on the SAME
    # accumulation decision), so it fixes the bug at the correct default
    # (0.0) rather than adding a sweep loop nothing here would consume.
    lump_sum = config.margin_available * 0.0 + cashout

    # Apples-to-apples: for each strategy, simulate it BOTH ways (the only
    # honest deduct-timing comparison — same allocation, only the deduction
    # timing differs). The previous closed-form compared a one-year lump
    # deduction against a 10-year spread, which is what produced the bogus
    # ~$43k "advantage" (issue #251).
    pairs = []  # list of (name, score_now, score_later)
    for name, strategy in discovered.items():
        scores = {}
        for deduct_later in (False, True):
            strat = replace(strategy, deduct_later=deduct_later)
            res = evaluate_strategy_with_simulation(
                name=name,
                strategy=strat,
                config=config,
                rate_path=rate_path,
                use_readvanceable=strat.prioritize_readvanceable,
                deduct_later=deduct_later,
                lump_sum=lump_sum,
                objective=objective,
                include_year_by_year=False,  # score-only caller — skip year_by_year serialization, #1058
            )
            scores[deduct_later] = res.get('objective_score', res.get('net_benefit', 0))
        pairs.append((name, scores[False], scores[True]))

    if not pairs:
        return None

    # The optimizer's recommended strategy is the top-ranked one; report its own
    # (apples-to-apples) deduct-now vs deduct-later delta so the figure agrees
    # with the simulated ranking. If that strategy is timing-neutral, surface the
    # most deduct-timing-sensitive strategy instead so the user sees the real
    # signal (still simulated, never the bogus closed-form $43k).
    top_ranked = max(pairs, key=lambda p: max(p[1], p[2]))
    if abs(top_ranked[2] - top_ranked[1]) < 1.0:
        chosen = max(pairs, key=lambda p: abs(p[2] - p[1]))
    else:
        chosen = top_ranked
    name, score_now, score_later = chosen

    return {
        'strategy': name,
        'deduct_now': score_now,
        'deduct_later': score_later,
        'advantage_later': score_later - score_now,
        'objective_name': objective.name,
    }


def _has_property_data(cfg: Dict) -> bool:
    """Check if cfg has enough property data for cash-out and LTV analysis."""
    prop = cfg.get('property', {})
    return (prop.get('house_value', 0) > 0
            and prop.get('mortgage_balance', 0) > 0
            and prop.get('margin_available', 0) > 0)


def _has_family_data(cfg: Dict) -> bool:
    """Check if cfg has family member data."""
    return 'family' in cfg and 'members' in cfg.get('family', {})


# ── Anchor & Overlay Presets (DP#5: anchors are decisions, overlays are sensitivities) ─

# DP#5: Anchor decisions represent actual choices the user is weighing
# (e.g., which mortgage rate to accept). These are NOT sensitivity parameters.
ANCHOR_PRESETS = {
    'renew_current': {
        'mortgage_rate': 0.05,  # DP#13: round-number fallback
        'label': 'Renew at current rate (5%)',
    },
    'renew_low': {
        'mortgage_rate': 0.035,  # DP#13: round-number fallback
        'label': 'Renew at low rate (3.5%)',
    },
    'refinance_fixed': {
        'mortgage_rate': 0.04,  # DP#13: round-number fallback
        'label': 'Refinance to fixed (4%)',
    },
}


def discover_rate_anchors(cfg: Dict) -> Dict[str, Dict]:
    """Auto-discover rate anchors from input.json refinance_options and renewal_options.

    DP#5: Anchors represent actual decisions the user is weighing.
    This function reads the user's actual rate offers from their input data
    and generates anchor presets dynamically, replacing hardcoded fallbacks.

    Returns a dict of anchor_name -> {mortgage_rate, label, source, heloc_rate, ...}
    """
    anchors = {}

    # 1. Current rate anchor (always available)
    current_rate = cfg.get('property', {}).get('mortgage_rate', 0.05)
    current_label = f'Renew at current rate ({current_rate*100:.2f}%)'
    anchors['renew_current'] = {
        'mortgage_rate': current_rate,
        'heloc_rate': current_rate,  # Same rate for HELOC and mortgage
        'label': current_label,
        'source': 'current',
    }

    # 2. Renewal options from property.renewal_options
    for opt in cfg.get('property', {}).get('renewal_options', []):
        name = opt.get('name', f"renew_{opt.get('type', 'unknown')}")
        # Create a clean anchor key from the name
        key = name.lower().replace(' ', '_').replace('-', '_')
        # Remove duplicate underscores
        while '__' in key:
            key = key.replace('__', '_')
        anchors[key] = {
            'mortgage_rate': opt.get('rate', 0.05),
            'heloc_rate': opt.get('rate', current_rate),
            'label': opt.get('name', key),
            'source': 'renewal',
            'term_years': opt.get('term_years'),
            'type': opt.get('type'),
            'renewal_rate_assumption': opt.get('renewal_rate_assumption'),
        }

    # 3. Refinance options from property.refinance_options
    for opt in cfg.get('property', {}).get('refinance_options', []):
        name = opt.get('name', f"refi_{opt.get('type', 'unknown')}")
        key = name.lower().replace(' ', '_').replace('-', '_')
        while '__' in key:
            key = key.replace('__', '_')
        anchors[key] = {
            'mortgage_rate': opt.get('rate', 0.05),
            'heloc_rate': opt.get('rate', current_rate),
            'label': opt.get('name', key),
            'source': 'refinance',
            'term_years': opt.get('term_years'),
            'type': opt.get('type'),
            'renewal_rate_assumption': opt.get('renewal_rate_assumption'),
        }

    return anchors

# DP#5: Sensitivity overlays are uncertain parameters that layer on top
# of anchor decisions. The same overlay applies across all anchors.
#
# Issue #285: These named overlay presets are data, not code. They are sourced
# from the user's input config under the `sensitivity_overlay_presets` key (see
# get_sensitivity_overlays). DEFAULT_SENSITIVITY_OVERLAYS holds the built-in
# fallback used when the config does not define any — this preserves identical
# behavior for existing scenarios that have no `sensitivity_overlay_presets` key.
DEFAULT_SENSITIVITY_OVERLAYS = {
    'conservative': {
        'investment_return': 0.05,
        'salary_growth': 0.01,
        'inflation': 0.03,
        'label': 'Conservative (5% return, 1% salary growth, 3% inflation)',
    },
    'moderate': {
        'investment_return': 0.07,
        'salary_growth': 0.02,
        'inflation': 0.025,
        'label': 'Moderate (7% return, 2% salary growth, 2.5% inflation)',
    },
    'aggressive': {
        'investment_return': 0.09,
        'salary_growth': 0.04,
        'inflation': 0.02,
        'label': 'Aggressive (9% return, 4% salary growth, 2% inflation)',
    },
}

# Backward-compatible alias: SENSITIVITY_OVERLAYS remains importable and equals
# the built-in defaults. Runtime code should prefer get_sensitivity_overlays(cfg)
# so user-defined presets in input config take effect (DP#5, issue #285).
SENSITIVITY_OVERLAYS = DEFAULT_SENSITIVITY_OVERLAYS


def get_sensitivity_overlays(cfg: Dict) -> Dict[str, Dict]:
    """Resolve named sensitivity overlay presets from the input config (DP#5).

    Issue #285: Overlay presets are data the user controls, not hardcoded source.
    Reads the `sensitivity_overlay_presets` key from the config; when absent,
    falls back to DEFAULT_SENSITIVITY_OVERLAYS so existing scenarios behave
    identically. Mirrors the discover_rate_anchors() config-sourcing pattern.

    Args:
        cfg: Loaded input configuration dict.

    Returns:
        Mapping of overlay name -> overlay parameter dict.
    """
    overlays = (cfg or {}).get('sensitivity_overlay_presets')
    if not overlays:
        return DEFAULT_SENSITIVITY_OVERLAYS
    return overlays

# ── Forecast Presets (composes ANCHOR + OVERLAY) ────────────────────────────
# Use ANCHOR_PRESETS and SENSITIVITY_OVERLAYS separately for fine-grained control.
# FORECAST_PRESETS bundles anchor + overlay for convenience.
FORECAST_PRESETS = {
    'conservative': {
        'investment_return': 0.05,
        'mortgage_rate': 0.055,
        'salary_growth': 0.01,
        'inflation': 0.03,
        'label': 'Conservative (5% return, 5.5% mortgage, 3% inflation)',
    },
    'moderate': {
        'investment_return': 0.07,
        'mortgage_rate': 0.05,  # DP#13: round-number placeholder
        'salary_growth': 0.02,
        'inflation': 0.025,
        'label': 'Moderate (7% return, 4.95% mortgage, 2.5% inflation)',
    },
    'aggressive': {
        'investment_return': 0.09,
        'mortgage_rate': 0.035,
        'salary_growth': 0.04,
        'inflation': 0.02,
        'label': 'Aggressive (9% return, 3.5% mortgage, 2% inflation)',
    },
}


def apply_preset(cfg: Dict, preset_name: str) -> Dict:
    """Apply a forecast preset overlay to the config.

    DP#5/D#21: presets are overlays on the base config, not replacements.
    Only override the variables that the preset specifies.

    DEPRECATED: Use apply_anchor_preset() + apply_sensitivity_overlay() instead
    to properly separate anchor decisions from sensitivity overlays (DP#5).
    """
    preset = FORECAST_PRESETS.get(preset_name)
    if not preset:
        return cfg

    cfg = deepcopy(cfg)
    if 'investment_return' in preset:
        # DP#21/#591: route through the one helper that targets return_model,
        # the engine's single source of truth. Writing assumptions.investment_return
        # directly is a silent no-op whenever a return_model block is present.
        set_return_rate(cfg, preset['investment_return'])
    if 'mortgage_rate' in preset and 'property' in cfg:
        cfg['property']['mortgage_rate'] = preset['mortgage_rate']
    if 'salary_growth' in preset and 'assumptions' in cfg:
        cfg['assumptions']['salary_growth'] = preset['salary_growth']

    return cfg


def apply_anchor_preset(cfg: Dict, anchor_name: str, discovered_anchors: Dict = None) -> Dict:
    """Apply an anchor preset to the config (DP#5: anchor decisions).

    Anchors represent actual decisions the user is weighing,
    not uncertain parameters. Examples: mortgage rate, cash-out amount.

    If discovered_anchors is provided, uses auto-discovered anchors from
    input.json refinance_options/renewal_options. Otherwise falls back to
    hardcoded ANCHOR_PRESETS (DP#13).
    """
    # Try discovered anchors first, then fall back to hardcoded
    anchor = None
    if discovered_anchors and anchor_name in discovered_anchors:
        anchor = discovered_anchors[anchor_name]
    elif anchor_name in ANCHOR_PRESETS:
        anchor = ANCHOR_PRESETS[anchor_name]

    if not anchor:
        return cfg

    cfg = deepcopy(cfg)
    if 'mortgage_rate' in anchor:
        if 'property' in cfg:
            cfg['property']['mortgage_rate'] = anchor['mortgage_rate']
    # DP#9/#595-B (epic #603 Track C Phase 2): this used to also write
    # cfg['heloc']['rate'] -- the losing spelling of the HELOC-rate
    # duplicate. heloc.rate had no production reader even before the
    # heloc.* block was deleted outright; assumptions.heloc_rate (below) is
    # the one scenario_discovery.py's strategy-discovery heuristics
    # actually consume (via config_access.resolve_heloc_rate(), issue
    # #677's canonical resolver -- NOT the same thing as #654's
    # property.heloc_rate, which is the base declared rate the core
    # simulation.py pricing engine reads; resolve_heloc_rate() checks
    # assumptions.heloc_rate FIRST specifically so this anchor override
    # wins over -- rather than being shadowed by -- a household's own
    # already-declared property.heloc_rate).
    if 'heloc_rate' in anchor:
        # Discovered anchors may specify a different HELOC rate
        if 'assumptions' in cfg:
            cfg['assumptions']['heloc_rate'] = anchor['heloc_rate']
    elif 'mortgage_rate' in anchor:
        # For hardcoded presets, HELOC rate = mortgage rate. DP#5: this is
        # the anchor's own explicit, labelled modeling choice for a
        # hypothetical renewal scenario ("assume the HELOC also reprices"),
        # not the #654/#677 bug pattern of silently substituting the
        # mortgage rate for an ALREADY-DECLARED, currently-true HELOC rate
        # -- ANCHOR_PRESETS never declares its own heloc_rate, so there is
        # no declared value being silently overridden here.
        if 'assumptions' in cfg:
            cfg['assumptions']['heloc_rate'] = anchor['mortgage_rate']

    return cfg


def apply_sensitivity_overlay(cfg: Dict, overlay_name: str,
                              overlays: Dict = None) -> Dict:
    """Apply a sensitivity overlay to the config (DP#5: sensitivity overlays).

    Overlays are uncertain parameters that layer on top of anchor decisions.
    The same overlay can be applied across all anchors.

    The overlay definitions are sourced from the input config (issue #285): they
    default to those declared under `sensitivity_overlay_presets` in `cfg`,
    falling back to DEFAULT_SENSITIVITY_OVERLAYS. Callers may pass `overlays`
    explicitly to override resolution.
    """
    if overlays is None:
        overlays = get_sensitivity_overlays(cfg)
    overlay = overlays.get(overlay_name)
    if not overlay:
        return cfg

    cfg = deepcopy(cfg)
    if 'investment_return' in overlay:
        # DP#21/#591: route through the one helper that targets return_model,
        # the engine's single source of truth. Writing assumptions.investment_return
        # directly is a silent no-op whenever a return_model block is present.
        set_return_rate(cfg, overlay['investment_return'])
    if 'salary_growth' in overlay and 'assumptions' in cfg:
        cfg['assumptions']['salary_growth'] = overlay['salary_growth']
    if 'inflation' in overlay:
        # issue #591: sensitivity_overlay_presets.*.inflation is declared in
        # the schema and was never applied.
        cfg.setdefault('assumptions', {})['inflation'] = overlay['inflation']

    return cfg


def compose_preset(cfg: Dict, anchor_name: str = None, overlay_name: str = None,
                    discovered_anchors: Dict = None, overlays: Dict = None) -> Dict:
    """Compose an anchor + overlay on the config (DP#5).

    This is the recommended way to apply presets: choose an anchor decision
    and a sensitivity overlay separately.

    Args:
        cfg: Base configuration dict
        anchor_name: Name from ANCHOR_PRESETS or discovered anchors
        overlay_name: Name of a sensitivity overlay preset (e.g., 'moderate')
        discovered_anchors: Auto-discovered anchors from input.json
        overlays: Sensitivity overlay presets; defaults to those resolved from
            cfg via get_sensitivity_overlays() (issue #285)

    Returns:
        Modified config dict (deep copy)
    """
    # Always start from a copy to avoid mutating the original
    cfg = deepcopy(cfg)
    if anchor_name:
        cfg = apply_anchor_preset(cfg, anchor_name, discovered_anchors)
    if overlay_name:
        cfg = apply_sensitivity_overlay(cfg, overlay_name, overlays=overlays)
    return cfg


def run_rate_comparison(cfg: Dict, input_path: str, discovered_anchors: Dict) -> List[Dict]:
    """Run optimization across all discovered rate anchors and return comparison.

    For each rate anchor (renewal option, refinance option), runs the
    full optimization at the best LTV level and produces a comparison table.

    Returns list of result dicts with rate anchor info added.
    """
    results = []
    brackets = default_tax_provider().get_combined_brackets()
    income = next((m['gross_income'] for m in cfg.get('family', {}).get('members', [])
                   if m.get('role') == 'primary'),
                  cfg.get('person', {}).get('annual_income', 0))

    for anchor_name, anchor in discovered_anchors.items():
        cfg_anchor = compose_preset(cfg, anchor_name=anchor_name,
                                     discovered_anchors=discovered_anchors)

        # issue #259: refinance to ltv_max through the authoritative overlay path
        # (same as the headline), so cash-out is recorded as debt and invested.
        anchor_ltv = max_refinance_ltv(cfg_anchor)
        anchor_overlay = _scenario_overlay(cfg_anchor, anchor_ltv,
                                           label=anchor.get('label', anchor_name))
        anchor_results = run_optimization(cfg_anchor, input_path,
                                          overlay=anchor_overlay)

        # Find best result
        if anchor_results:
            best = max(anchor_results, key=lambda r: r.get('net_benefit', 0))
            best['anchor_name'] = anchor_name
            best['anchor_label'] = anchor.get('label', anchor_name)
            best['mortgage_rate'] = anchor.get('mortgage_rate', 0)
            best['heloc_rate'] = anchor.get('heloc_rate', anchor.get('mortgage_rate', 0))
            best['source'] = anchor.get('source', 'unknown')

            # Compute after-tax HELOC cost
            rate = marginal_rate(income, brackets)
            heloc_rate = best['heloc_rate']
            best['after_tax_heloc_cost'] = heloc_rate * (1 - rate)
            best['net_spread'] = resolve_return_rate(cfg_anchor) - best['after_tax_heloc_cost']

            results.append(best)

    return results


def print_rate_comparison(results: List[Dict]) -> None:
    """Print formatted rate comparison table."""
    if not results:
        return

    print(f"\n{'=' * 120}")
    print(f"  💹 RATE COMPARISON — Best strategy at each rate option")
    print(f"{'=' * 120}")
    print(f"\n  {'Rate Option':<30s} {'Rate':>6s} {'After-tax':>10s} {'Spread':>8s} {'Net Benefit':>12s} {'Total Debt':>12s}")
    print(f"  {'-' * 80}")

    for r in sorted(results, key=lambda x: ranking_key(x, x.get('net_benefit', 0)), reverse=True):
        rate_pct = f"{r.get('mortgage_rate', 0)*100:.2f}%"
        at_cost = f"{r.get('after_tax_heloc_cost', 0)*100:.2f}%"
        spread = f"{r.get('net_spread', 0)*100:.2f}%"
        net = r.get('net_benefit', 0)
        debt = r.get('total_debt', 0)
        label = r.get('anchor_label', r.get('anchor_name', '?'))
        marker = ' ★' if r == max(results, key=lambda x: x.get('net_benefit', 0)) else ''
        print(f"  {label:<30s} {rate_pct:>6s} {at_cost:>10s} {spread:>8s} ${net:>10,.0f} ${debt:>10,.0f}{marker}")

    # Print recommendation
    best = max(results, key=lambda x: x.get('net_benefit', 0))
    print(f"\n  💡 Best rate option: {best.get('anchor_label', best.get('anchor_name', '?'))} "
          f"at {best.get('mortgage_rate', 0)*100:.2f}% "
          f"→ Net benefit ${best.get('net_benefit', 0):,.0f}")


def build_parser() -> argparse.ArgumentParser:
    """The CLI's argument parser, extracted from main() so a test can call
    ``format_help()`` on it directly (issue #658: a bare ``%`` in a help
    string crashed ``--help`` via argparse's ``%``-interpolation; the guard
    invokes this rather than spawning a subprocess -- faster and cleaner).
    """
    parser = argparse.ArgumentParser(description="Strategy Optimizer")
    parser.add_argument("--input", default="input.json", help="Path to input JSON file")
    parser.add_argument("--export-csv", action="store_true")
    parser.add_argument("--export-config", nargs='?', const='-',
                        help='Export current config as JSON (to file or stdout with -). DP#24: config round-trips.')
    parser.add_argument("--html", nargs='?', const="optimizer_report.html",
                       help="Generate standalone HTML report")
    parser.add_argument("--json", nargs='?', const="optimizer_report.json",
                       help="Export machine-readable JSON report")
    parser.add_argument("--txt", nargs='?', const="optimizer_report.txt",
                       help="Export plain-text report to file")
    parser.add_argument("--md", nargs='?', const="optimizer_report.md",
                       help="Export GitHub-flavored Markdown report to file")
    parser.add_argument("--preset", choices=['conservative', 'moderate', 'aggressive'],
                        # Issue #658: argparse runs every help string through
                        # %-interpolation, so a literal percent MUST be escaped
                        # as %% or --help crashes with "not enough arguments for
                        # format string". The rendered output shows a single %.
                        help='Forecast preset: conservative(5%%r/5.5%%m), moderate(7%%/4.95%%), aggressive(9%%/3.5%%). DEPRECATED: use --anchor and --overlay separately (DP#5).')
    parser.add_argument("--anchor", choices=None,
                        help='Anchor decision preset (DP#5): which mortgage/refinance scenario to model. Use --list-anchors to see available options.')
    parser.add_argument("--overlay",
                        help='Sensitivity overlay preset (DP#5): which return/growth/inflation assumptions. '
                             'Names come from `sensitivity_overlay_presets` in input.json '
                             f'(defaults: {", ".join(DEFAULT_SENSITIVITY_OVERLAYS)})')
    parser.add_argument("--compare-rates", action='store_true',
                        help='Run optimization across all rate anchors from input.json and show comparison table')
    parser.add_argument("--list-anchors", action='store_true',
                        help='List all available anchor presets (hardcoded + discovered from input.json)')
    parser.add_argument("--template", nargs='?', const='-',
                        help='Output config template')
    parser.add_argument("--save-session", nargs='?', const='',
                        help='Append this optimization run to a JSONL session file '
                             '(issue #239). Default: optimisations.jsonl next to '
                             'input.json. Pass a path to override. Records '
                             'include the full input, year-by-year actions, '
                             'returns, balances, git commit id, and timestamp.')
    parser.add_argument("--runway-sweep", action='store_true',
                        help='Issue #758: sweep the income-shock DATE and show the '
                             'runway curve (now vs +12mo vs +24mo). Re-runs the '
                             'optimizer once per shock date against the household\'s '
                             'ONE authored decisions.income[] shock scenario, so it '
                             'is OPT-IN (it multiplies the run) -- not on by default.')
    # Issue #862 (DP#22): the objective is data; --objective picks which one the
    # ranking is scored under, overriding a contract's decisions.objective for
    # ad-hoc comparison. No argparse `choices=` (which would emit its own terse
    # error): resolve_objective refuses an unknown name loudly (DP#32), naming
    # the value and listing the valid names -- and --list-objectives prints the
    # menu with descriptions.
    parser.add_argument("--objective", default=None,
                        help='Optimization objective to rank strategies under '
                             '(issue #862). Overrides the contract\'s '
                             'decisions.objective. Default: max_net_benefit. '
                             'See --list-objectives for the full menu.')
    parser.add_argument("--list-objectives", action='store_true',
                        help='List the available optimization objectives '
                             '(name + description) and exit.')
    parser.add_argument("--workers", type=int, default=None,
                        help='Number of worker processes for the scenario '
                             'sweep (perf). Each strategy candidate is an '
                             'independent pure fold, dispatched across cores. '
                             '1 = serial (identical to the pre-parallel path); '
                             'omitted = OPTIMIZE_WORKERS env, else the CPUs '
                             'this process may use (its affinity mask) minus 1. '
                             'Workers use the forkserver start method; a task '
                             'running longer than OPTIMIZE_TASK_TIMEOUT seconds '
                             '(default 3600) fails with PoolStallError instead '
                             'of hanging. When running several jobs at once, '
                             'keep runs x workers within the available CPUs. '
                             'Results are collected in a fixed order, so the '
                             'ranking is deterministic regardless of worker '
                             'count.')
    return parser


def _record_asset_location(cfg: Dict, input_path: str,
                           objective: ObjectiveFunction) -> Optional[Dict]:
    """Issue #473: compute + surface the tax-efficient asset-location placement.

    DP#16: gated inside ``recommend_asset_location`` on the household actually
    declaring a foreign sleeve on its registered accounts -- no CLI flag, and no
    extra optimizer pass for the households (the golden included) that have not
    asked this question, for which this returns ``None`` and prints nothing.

    When a recommendation exists it is recorded onto ``cfg['assumptions']``
    (mirroring runway/decumulation_shortfall) so the JSON/HTML/TXT surfaces read
    the SAME recommendation the console prints (DP#9), and returned.
    """
    from asset_location_optimize import (
        recommend_asset_location, format_asset_location)
    asset_location = recommend_asset_location(cfg, input_path, objective=objective)
    if asset_location is None:
        return None
    cfg.setdefault('assumptions', {})['asset_location'] = asset_location
    print()
    print(format_asset_location(asset_location))
    return asset_location


def _record_cross_member_asset_location(cfg: Dict) -> Optional[Dict]:
    """Issue #859 Part B: compute + surface the cross-member asset-location
    placement (which MEMBER's registered account shelters the foreign sleeve for
    the best FAMILY after-tax outcome, #861).

    DP#16/DP#32: gated inside ``recommend_cross_member_location`` on the family
    actually declaring an ``asset_location.cross_member_sleeve`` -- no CLI flag,
    and nothing printed for the households (the golden included) that have not
    asked this question, for which this returns ``None``. The module never
    touches the simulation, so surfacing it cannot move the golden trajectory.

    Real-contract reach is gated on #917 (the adapter threads only ``non_reg``
    composition today); this is reachable from an internally-built multi-member
    config. When a recommendation exists it is recorded onto ``cfg['assumptions']``
    (mirroring #473's asset_location, DP#9) and returned.
    """
    from asset_location_optimize import (
        recommend_cross_member_location, format_cross_member_location)
    rec = recommend_cross_member_location(cfg)
    if rec is None:
        return None
    cfg.setdefault('assumptions', {})['cross_member_asset_location'] = rec
    print()
    print(format_cross_member_location(rec))
    return rec


def _record_risk_allocation(cfg: Dict) -> Optional[Dict]:
    """Issue #474: compute + surface the risk-aware equity/fixed-income mix.

    DP#16/DP#32: gated inside ``recommend_allocation`` on the household actually
    declaring ``portfolio.risk_tolerance`` -- no CLI flag, and nothing printed
    for the households (the golden included) that have not asked this question,
    for which this returns ``None``. The module never touches the simulation, so
    surfacing it cannot move the golden trajectory.

    When a recommendation exists it is recorded onto ``cfg['assumptions']``
    (mirroring #473's asset_location) so the JSON/HTML/TXT surfaces read the SAME
    recommendation the console prints (DP#9), and returned.
    """
    from risk_allocation import recommend_allocation, format_allocation
    risk_allocation = recommend_allocation(cfg)
    if risk_allocation is None:
        return None
    cfg.setdefault('assumptions', {})['risk_allocation'] = risk_allocation
    print()
    print(format_allocation(risk_allocation))
    return risk_allocation


def main():
    parser = build_parser()
    args = parser.parse_args()

    # Issue #232 slice 3 (DP#25/DP#9): the exploration reports' rendering lives
    # in the reporting layer. Import the printers HERE rather than at module
    # scope, so this module does not re-export them under the old private names
    # -- the caller renders, the seam only ranks.
    from output_plugins import (
        _print_borrow_to_invest_report,
        _print_decumulation_shortfall_report,
        _print_deduction_schedule_report,
        _print_income_scenario_report,
        _print_ltv_exploration,
        _print_property_funding_report,
        _print_structure_report,
    )

    # Perf: fix the scenario-sweep worker count for this run. An explicit
    # --workers wins over the OPTIMIZE_WORKERS env / default; --workers 1 forces
    # the serial path (provably identical to the pre-parallel version).
    if args.workers is not None:
        set_workers(args.workers)
    # #292: refuse a malformed OPTIMIZE_TASK_TIMEOUT up front, even on a run
    # that ends up serial, so a typo is reported rather than silently ignored.
    process_pool.task_timeout_from_env(os.environ.get('OPTIMIZE_TASK_TIMEOUT'))

    # Issue #862 (DP#22): the objective menu -- no input document needed, since
    # the objectives are a static registry, not derived from the household.
    if args.list_objectives:
        print(f"\n{'=' * 80}")
        print(f"  🎯 AVAILABLE OPTIMIZATION OBJECTIVES")
        print(f"{'=' * 80}")
        print(f"\n  The optimizer RANKS; you CHOOSE (DP#22). Select one with")
        print(f"  --objective <name> or a contract's decisions.objective.")
        print(f"  Default (nothing declared): max_net_benefit\n")
        for line in _list_objectives_text():
            print(line)
        return

    if args.template is not None:
        # Epic #603 Track C Phase 2b: the template is now the input contract's
        # own populated example (schema/example.json), the only committed
        # document that validates against schema/input_schema.json +
        # schema/countries/canada/input_schema.json -- the deleted root
        # input_schema.json was an example-instance file of the retired
        # legacy shape, not the contract itself (DP#9).
        import shutil
        schema_path = contract_schema.EXAMPLE_PATH
        if args.template == '-':
            with open(schema_path) as f:
                print(f.read())
        else:
            shutil.copy2(schema_path, args.template)
            print(f'Template written to {args.template}')
        return

    # Epic #603 Track C Phase 2b: args.input is a contract document (the
    # sole wire format) -- validate + map to the internal shape this CLI's
    # discovery/optimization pipeline (discover_rate_anchors,
    # get_sensitivity_overlays, build_all_overlays, ...) operates on.
    import input_contract
    cfg = input_contract.load_and_map(args.input)
    # Issue #239: keep the verbatim input config (before preset overlays) so
    # the session record stores exactly what the user provided.
    raw_cfg = deepcopy(cfg)

    # Issue #862 (DP#22/DP#5): resolve the objective ONCE, here, off the
    # freshly-loaded config -- before any --anchor/--overlay/--preset rebuild of
    # cfg -- so the choice survives regardless of what the overlay path does to
    # the internal shape, and every scoring pass below is handed the SAME
    # ObjectiveFunction. CLI --objective wins over the contract's
    # decisions.objective, which wins over the max_net_benefit default. An
    # unknown name is refused loudly (DP#32) rather than silently scored under
    # the default.
    try:
        objective = resolve_objective(args.objective, cfg)
    except ObjectiveSelectionError as e:
        print(f"Error: {e}")
        return
    # DP#5 + DP#24: Auto-discover rate anchors from input.json
    discovered_anchors = discover_rate_anchors(cfg)
    # DP#5 + issue #285: Sensitivity overlay presets are sourced from input config
    sensitivity_overlays = get_sensitivity_overlays(cfg)

    # Merge discovered anchors with hardcoded presets (discovered takes priority)
    all_anchors = {**ANCHOR_PRESETS, **discovered_anchors}

    # --list-anchors: show all available anchor presets and exit
    if args.list_anchors:
        print(f"\n{'=' * 80}")
        print(f"  💹 AVAILABLE RATE ANCHORS")
        print(f"{'=' * 80}")
        print(f"\n  Hardcoded presets (fallback):")
        for name, preset in ANCHOR_PRESETS.items():
            marker = ' (overridden by input.json)' if name in discovered_anchors else ''
            print(f"    {name}: {preset['label']} — {preset['mortgage_rate']*100:.2f}%{marker}")
        print(f"\n  Discovered from input.json:")
        for name, preset in discovered_anchors.items():
            print(f"    {name}: {preset.get('label', name)} — {preset.get('mortgage_rate', 0)*100:.2f}% ({preset.get('source', 'unknown')})")
        if not discovered_anchors:
            print(f"    (no renewal_options or refinance_options found in input.json)")
        return

    # Validate --anchor against all available anchors
    if args.anchor and args.anchor not in all_anchors:
        print(f"Error: Unknown anchor '{args.anchor}'. Available anchors:")
        for name in all_anchors:
            print(f"  {name}")
        return

    # Validate --overlay against config-sourced overlays (issue #285)
    if args.overlay and args.overlay not in sensitivity_overlays:
        print(f"Error: Unknown overlay '{args.overlay}'. Available overlays:")
        for name in sensitivity_overlays:
            print(f"  {name}")
        return

    # --compare-rates: run across all rate anchors and show comparison
    if args.compare_rates:
        rate_results = run_rate_comparison(cfg, args.input, discovered_anchors)
        if rate_results:
            print_rate_comparison(rate_results)
        else:
            print("No rate anchors found. Add renewal_options or refinance_options to input.json.")
        return

    # DP#5: apply anchor + overlay separately (preferred), or legacy preset
    if args.anchor or args.overlay:
        cfg = compose_preset(cfg, anchor_name=args.anchor, overlay_name=args.overlay,
                             discovered_anchors=discovered_anchors,
                             overlays=sensitivity_overlays)
    elif args.preset:
        cfg = apply_preset(cfg, args.preset)

    # DP#24: --export-config round-trips SimulationConfig's INTERNAL dict
    # shape (unchanged by epic #603 Track C Phase 2b -- see
    # simulation_config.py's from_dict docstring). NOTE (honest limitation,
    # not silently broken): this is not a contract document -- feeding this
    # export back in via --input will fail validate_contract, because
    # to_dict() was never rewritten to emit the contract shape. That reverse
    # mapping (internal shape -> contract document) is real, separate work,
    # not part of this phase's ingestion-boundary rewrite.
    if args.export_config is not None:
        config = SimulationConfig.from_dict(cfg)
        exported = config.to_dict()
        if args.export_config == '-':
            print(json.dumps(exported, indent=2))
        else:
            with open(args.export_config, 'w') as f:
                json.dump(exported, f, indent=2)
            print(f"Config exported to {args.export_config}")
        return

    brackets = default_tax_provider().get_combined_brackets()
    use_new_format = _has_family_data(cfg)

    if use_new_format:
        primary = find_member_by_role(cfg['family']['members'], 'primary', {})  # #699 seam
        spouse_mem = find_member_by_role(cfg['family']['members'], 'spouse', {})
        income = primary.get('gross_income', 0)  # DP#13: personal data, not a default
        spouse_income = spouse_mem.get('gross_income', 0)
    else:
        income = cfg['person']['annual_income']
        spouse_income = 0

    # issue #663/DP#32: "no HELOC" is a first-class state, not a missing key
    # or a $0 margin_available. A contract with no kind=heloc liability has
    # no margin_available key at all (input_contract.py deliberately omits
    # it); has_readvanceable_facility() is the one predicate every consumer
    # asks instead of indexing/defaulting the key directly.
    has_heloc = has_readvanceable_facility(cfg)
    mortgage_balance = cfg.get('property', {}).get('mortgage_balance', 0)
    house_value = cfg.get('property', {}).get('house_value', 0)
    ltv_max = max_refinance_ltv(cfg)
    cash_out = _cashout_for_ltv(cfg, ltv_max)
    # DP#13: a missing investment_return is missing data, not a 7% opinion.
    # Fall back to a round placeholder that makes the absence obvious.
    # DP#21: resolved from return_model (issue #591), not the deprecated
    # assumptions.investment_return scalar, so this reflects any overlay
    # (--overlay/--preset) actually applied to cfg above.
    ret = resolve_return_rate(cfg, default=0)

    rate = marginal_rate(income, brackets)

    print("\n" + "=" * 120)
    print("🏦 STRATEGY OPTIMIZER")
    print("=" * 120)
    print(f"\n  📋 INPUTS (from {args.input})")
    if args.preset:
        print(f"     ⚡ Preset: {args.preset} — {FORECAST_PRESETS[args.preset]['label']}")
    if args.anchor:
        anchor_info = all_anchors.get(args.anchor, {})
        print(f"     ⚓ Anchor: {args.anchor} — {anchor_info.get('label', 'unknown')} ({anchor_info.get('mortgage_rate', 0)*100:.2f}%)")
    if args.overlay:
        overlay_info = sensitivity_overlays.get(args.overlay, {})
        print(f"     🌦️ Overlay: {args.overlay} — {overlay_info.get('label', 'unknown')}")
    print(f"     Income: ${income:,.0f} → Marginal rate: {rate*100:.2f}%")
    if spouse_income:
        print(f"     Spouse income: ${spouse_income:,.0f}")
    print(f"     House: ${house_value:,.0f} | Mortgage: ${mortgage_balance:,.0f}")
    if has_heloc:
        margin = cfg.get('property', {}).get('margin_available', 0)
        # Issue #677: this used to read property.mortgage_rate as a
        # stand-in for the HELOC's own rate -- the exact aliasing bug the
        # comment in the `else` branch below already calls out as #654's,
        # still live right here. Resolved via the canonical helper instead.
        heloc_rate = resolve_heloc_rate(cfg, default=0.0)
        sm_cost = heloc_rate * (1 - rate)
        print(f"     Margin: ${margin:,.0f} | Cash-out: ${cash_out:,.0f} | Total: ${margin + cash_out:,.0f}")
        print(f"     HELOC: {heloc_rate*100:.2f}% → After-tax (SM): {sm_cost*100:.2f}%")
        print(f"     Net spread: {ret*100:.0f}% - {sm_cost*100:.2f}% = {(ret - sm_cost)*100:.2f}%")
    else:
        # Symptom 2 (#663): there is no HELOC on this contract -- do not
        # print a HELOC rate, an after-tax SM cost, or a net spread for a
        # strategy this household structurally cannot execute. The
        # mortgage rate is NOT a stand-in for a HELOC rate (that aliasing
        # is #654's bug); simply don't quote one.
        n_sm_strategies = len({s.name for s in STRATEGIES.values() if s.prioritize_readvanceable})
        print(f"     Cash-out: ${cash_out:,.0f}")
        print(f"     Smith Manoeuvre unavailable: no readvanceable line on this "
              f"contract ({n_sm_strategies} strateg{'y' if n_sm_strategies == 1 else 'ies'} skipped).")

    # Model fidelity (issue #585 / DP#32): units + any approximation that
    # biases a headline figure for this run — printed unconditionally, not
    # buried in a docstring only the source reader ever sees. The objective is
    # named because several caveats are objective-specific (a pre-tax
    # terminal-wealth caveat must not fire for an after-tax objective); issue
    # #862 makes it the RESOLVED objective (CLI/contract/default), so the
    # caveats reflect the objective the ranking below is actually scored on.
    print(f"\n  🔍 MODEL FIDELITY")
    for line in model_fidelity.render_text(cfg, objective.name):
        print(f"     {line}")

    # RRSP optimization summary
    rrsp_room_primary = primary.get('rrsp_room_accumulated', 0) if use_new_format else cfg.get('accounts', {}).get('rrsp_room', 0)
    rrsp_room_spouse = spouse_mem.get('rrsp_room_accumulated', 0) if use_new_format else cfg.get('accounts', {}).get('spouse_rrsp_room', 0)
    rrsp_room = rrsp_room_primary + rrsp_room_spouse
    if rrsp_room > 0:
        # Issue #251: the deduct-timing comparison is DERIVED FROM THE SIMULATION
        # (the single source of truth), not a standalone closed-form. We run each
        # discovered strategy both ways (deduct_later False/True) and report the
        # best of each bucket — mirroring simulate.py's deduct_later_options anchor.
        timing = simulated_deduct_timing(cfg, args.input, objective=objective)
        if timing is not None:
            advantage = timing['advantage_later']
            print(f"\n  🎯 RRSP DEDUCTION TIMING (Room: ${rrsp_room:,.0f}) — simulated [{timing['strategy']}]")
            print(f"     Deduct now:   ${timing['deduct_now']:,.0f}")
            print(f"     Deduct later: ${timing['deduct_later']:,.0f}")
            if advantage > 0:
                print(f"     Advantage of deduct later: ${advantage:,.0f}")
            elif advantage < 0:
                print(f"     Advantage of deduct now:   ${-advantage:,.0f}")
            else:
                print("     Deduct timing is neutral for this strategy.")

    # ── Auto: Minimum extraction analysis (when property data available) ──
    if _has_property_data(cfg):
        plan = compute_min_extraction(cfg, brackets, investment_return=resolve_return_rate(cfg),
                                      max_ltv=ltv_max)
        print_cashout_report(plan)

    # ── Auto: LTV exploration (when property data available) ──
    if _has_property_data(cfg):
        ltv_results = explore('ltv', cfg, args.input, objective=objective)
        _print_ltv_exploration(ltv_results)
    else:
        ltv_results = None

    # ── Strategy ranking at current LTV, across every declared income scenario ──
    # issue #259: the headline refinances to ltv_max through the authoritative
    # overlay path (same as simulate.py and the LTV-exploration 80% row), so the
    # cash-out is recorded as debt and invested — not silently dropped.
    # year_by_year is always threaded through (issue #248); the JSONL session
    # logger (issue #239) persists it via --save-session below.
    # issue #665: decisions.income[] ("stay at current job" / "salary cut" /
    # "job loss, EI only") is run for real here — one full optimization pass
    # PER declared income scenario, not just the base config's income.
    results = explore('income_scenario', cfg, args.input, ltv_max=ltv_max,
                      objective=objective)
    n_income_scenarios = len(set(r['income_scenario_id'] for r in results))

    # Issue #707: record the worst-case decumulation shortfall onto cfg BEFORE
    # any surface renders, so the model_fidelity caveat (which reads
    # assumptions.decumulation_shortfall) fires identically in TXT/JSON/HTML,
    # and the dedicated console section below names the same year and gap.
    # Stored under `assumptions` (mirroring #685's assumptions.rate_path_conflicts)
    # because a top-level key would be rejected by _validate_internal_shape
    # (build_overlay_config -> from_dict is on every HtmlReport path).
    cfg.setdefault('assumptions', {})['decumulation_shortfall'] = worst_drawdown_shortfall(results)
    # Issue #170: record whether any ranked scenario refused a declared RRSP
    # contribution (over-room slice clipped to $0) onto cfg BEFORE any surface
    # renders, so the model_fidelity caveat (which reads
    # assumptions.rrsp_contribution_refused) fires identically in TXT/JSON/
    # HTML. Same bridge, same spelling, as decumulation_shortfall above
    # (#707/DP#9); the worst-across-scenarios reduction is the pure
    # ``worst_rrsp_refusal`` beside the summarizer.
    from rules_contributions import worst_rrsp_refusal
    cfg.setdefault('assumptions', {})['rrsp_contribution_refused'] = \
        worst_rrsp_refusal([r.get('rrsp_refusal') for r in results
                            if isinstance(r, dict)])
    # Issue #286: record whether any ranked scenario carried an RRSP
    # deduction forward (a contribution above the year's useful deduction)
    # onto cfg BEFORE any surface renders -- same bridge as above.
    from rules_contributions import worst_rrsp_deduction_carry_forward
    cfg.setdefault('assumptions', {})['rrsp_deduction_carried_forward'] = \
        worst_rrsp_deduction_carry_forward(
            [r.get('rrsp_deduction_carry_forward') for r in results
             if isinstance(r, dict)])
    # Issue #141: record whether any ranked scenario denied a superficial
    # loss (the ITA s.53(1)(c) window) onto cfg BEFORE any surface renders,
    # so the model_fidelity caveat (which reads assumptions.superficial_loss)
    # fires identically in TXT/JSON/HTML. Same bridge, same spelling, as
    # rrsp_contribution_refused above (#170/#707/DP#9); the
    # worst-across-scenarios reduction is the pure ``worst_superficial_loss``
    # beside the per-trajectory ``summarize_superficial_loss``.
    from superficial_loss import summarize_superficial_loss, worst_superficial_loss
    cfg.setdefault('assumptions', {})['superficial_loss'] = \
        worst_superficial_loss([
            summarize_superficial_loss(r.get('year_by_year', []))
            for r in results if isinstance(r, dict)])
    # Issue #758: record the worst-case (shortest-runway) scenario's verdict
    # onto cfg BEFORE any surface renders, so the model_fidelity runway caveats
    # (which read assumptions.runway) fire identically in TXT/JSON/HTML and the
    # console runway section below names the same scenario. Same bridge, same
    # spelling, as decumulation_shortfall above (DP#9).
    from runway import worst_runway_summary
    cfg.setdefault('assumptions', {})['runway'] = worst_runway_summary(results)
    _print_decumulation_shortfall_report(results, cfg)
    # Issue #488: the best deduction schedule for declared contributions.
    _print_deduction_schedule_report(results)

    # Issue #758: the shock-date sweep -- OPT-IN (--runway-sweep), because it
    # re-runs the optimizer once per shock date. Shows runway for a shock now
    # vs in 12 vs 24 months: the curve, not a point. Skipped silently when the
    # household authored no dated income shock (run_runway_sweep returns []).
    runway_sweep_curve = _record_runway_sweep(args, cfg, args.input, ltv_max,
                                              objective=objective)

    # DP#8/DP#25: the ranked-strategies table is pure presentation over
    # `results`, which are already plain Python — it never needed pandas and
    # works identically in every environment.
    # Issue #862 (DP#22): rank on the RESOLVED objective's score, not a
    # hardcoded net_benefit, so a chosen --objective / decisions.objective
    # actually reorders the headline. objective_score == net_benefit for the
    # default max_net_benefit (same underlying compute_net_benefit), so the
    # default run's ordering is unchanged; a non-default objective ranks by
    # what it measures.
    results_sorted = sorted(
        results,
        key=lambda r: ranking_key(r, r.get('objective_score', r.get('net_benefit', 0))),
        reverse=True)
    _print_headline_basis(cfg, ltv_max)
    if n_income_scenarios > 1:
        print(f"  ({n_income_scenarios} income scenarios from decisions.income[] — see "
              f"RECOMMENDATION BY INCOME SCENARIO below)")
        print(f"\n  {'#':<3} {'Strategy':<40} {'Income scenario':<20} {'Net':>9}")
        print(f"  {'-'*85}")
        for i, r in enumerate(results_sorted):
            name = r.get('strategy', '?')
            if r.get('deduct_later'):
                name += " 📋"
            print(f"  {i+1:<3} {name:<40} {r.get('income_scenario_label', '?'):<20} "
                  f"${r.get('net_benefit', 0)/1000:>7.0f}k")
    else:
        print(f"\n  {'#':<3} {'Strategy':<55} {'Net':>9}")
        print(f"  {'-'*70}")
        for i, r in enumerate(results_sorted):
            name = r.get('strategy', '?')
            if r.get('deduct_later'):
                name += " 📋"
            print(f"  {i+1:<3} {name:<55} ${r.get('net_benefit', 0)/1000:>7.0f}k")

    # Issue #672: a household that declared its estate elections (`estate` is
    # a required schema key, so every contract-sourced run does) has told the
    # tool who dies first and what the rollover election is -- it has asked
    # to be scored on it. net_benefit above is EXACTLY insensitive to those
    # elections (#661's VOI sweep, measured, not theorised); print the same
    # strategies ranked by max_after_tax_estate side by side, rather than
    # leaving that $0 sensitivity invisible.
    if estate_is_declared(cfg):
        _print_estate_ranking(results_sorted, results)

    _print_income_scenario_report(results)

    # Issue #473: asset-location placement as an optimizable dimension.
    _record_asset_location(cfg, args.input, objective)

    # Issue #859 Part B: asset location ACROSS family members.
    _record_cross_member_asset_location(cfg)

    # Issue #474: risk-aware equity/fixed-income allocation recommendation.
    _record_risk_allocation(cfg)

    # Issue #687: mortgage-STRUCTURE ranking (all-mortgage vs. readvanceable
    # vs. mortgage+revolving-line), per declared income scenario. DP#16:
    # gated on the household actually having declared
    # decisions.mortgage.structure_options -- no CLI flag, no opt-in, and no
    # extra optimizer pass for the households that have not asked this
    # question yet.
    #
    # Issue #845: the cross is composed ONCE here and handed to both the
    # scorer and the reporter, so the tables and the "NOT SCORED" notice
    # cannot disagree about which cells existed (DP#9).
    if cfg.get('property', {}).get('structure_options'):
        structure_cells = structure_refinance_cells(cfg)
        structure_results = explore(
            'mortgage_structure', cfg, args.input, cells=structure_cells,
            objective=objective)
        _print_structure_report(structure_results, cells=structure_cells)

    # Issue #1011: property-purchase FUNDING ranking (all-cash vs. down-
    # payment+mortgage at declared LTV), per declared income scenario. DP#16:
    # gated on the household actually having declared
    # ``purchase.funding_options`` on a dated purchase -- no CLI flag, no
    # opt-in, and no extra optimizer pass for the households that have not
    # asked this question yet. The gate reads the SAME cells the scorer and
    # reporter consume (DP#9), so a household with no funding_options never
    # reaches the exploration and the golden trajectory is byte-identical
    # to #967/#696 (DP#32).
    from scenario_discovery import discover_property_funding_cells
    if discover_property_funding_cells(cfg):
        funding_results = explore(
            'property_funding', cfg, args.input, objective=objective)
        _print_property_funding_report(funding_results)

    # Issue #1036: borrow-to-invest ranking (draw $X against a declared HELOC
    # at year 0, invest in non-reg, deduct the interest under ITA s.20(1)(c)).
    # DP#16: gated on the household actually having declared
    # ``decisions.borrow_to_invest`` -- no CLI flag, no opt-in, and no extra
    # optimizer pass for the households that have not asked this question yet.
    # A mortgage-free household with a HELOC can express leverage this way; a
    # household that declares none never reaches the exploration and the golden
    # trajectory is byte-identical (DP#32).
    if cfg.get('borrow_to_invest_options'):
        btv_results = explore(
            'borrow_to_invest', cfg, args.input, objective=objective)
        _print_borrow_to_invest_report(btv_results)

    # ── Export ── (DP#15: output files go to ~/.cache, not repo root)
    if args.export_csv:
        _export_ranked_csv(results, ltv_results)

    # Pluggable output formats work without pandas (DP#8): HTML/JSON/TXT
    # and the year-by-year long-format CSV (issue #248).
    _export_reports(args, results, cfg)
    _save_session_if_requested(args, results, raw_cfg, all_anchors)

    print()


def _export_ranked_csv(results: List[Dict], ltv_results: Optional[List[Dict]]) -> None:
    """Write the flat ranked-summary CSV(s) requested via ``--export-csv``.

    Issue #367: pandas is an optional runtime dependency (see pyproject.toml)
    used *only* here — the ranked-strategies table and every other output
    format (HTML/JSON/TXT, year-by-year CSV) are plain Python and work
    without it. When pandas is missing, this used to silently skip writing
    ``strategy_results.csv`` / ``ltv_exploration_results.csv`` with no error
    and no message: a user who explicitly asked for ``--export-csv`` would
    quietly get one file instead of two (or none) and never know why. Same
    failure class as the rest of epic #603 — absence must fail loudly, not
    substitute a quieter, wrong-er result.
    """
    try:
        import pandas as pd
    except ImportError as exc:
        raise ModuleNotFoundError(
            "--export-csv requires pandas, which is not installed. "
            "Install it with `pip install pandas` or `pip install -e '.[dev]'`."
        ) from exc

    from output_paths import output_path

    df = pd.DataFrame(results).sort_values('net_benefit', ascending=False)
    csv_path = output_path("strategy_results.csv")
    # Drop the nested per-year series column from the flat summary CSV;
    # it is exported separately as a tidy long-format file (issue #248).
    df.drop(columns=['year_by_year'], errors='ignore').to_csv(csv_path, index=False)
    print(f"\n  📁 Strategy results exported to {csv_path}")
    if ltv_results:
        ltv_path = output_path("ltv_exploration_results.csv")
        pd.DataFrame(ltv_results).to_csv(ltv_path, index=False)
        print(f"  📁 LTV results exported to {ltv_path}")


def _save_session_if_requested(args, results: List[Dict], raw_cfg: Dict,
                              all_anchors: Dict) -> None:
    """Append this optimization run to a JSONL session file (issue #239).

    No-op when ``--save-session`` was not passed. Otherwise appends one JSON
    line to ``optimisations.jsonl`` next to ``input.json`` (or the path given
    to ``--save-session``), capturing the verbatim input, the per-scenario
    year-by-year series, git commit id, and timestamp so successive runs can
    be compared as input.json and code change.
    """
    if args.save_session is None:
        return
    from session_log import (
        build_session_record, save_session as write_session, default_session_path,
    )
    anchor_info = all_anchors.get(args.anchor, {}) if args.anchor else None
    session_path = args.save_session if args.save_session else default_session_path(args.input)
    record = build_session_record(
        input_path=args.input,
        input_cfg=raw_cfg,
        results=results,
        objective_name=(results[0].get('objective_name', '') if results else ''),
        extra={
            'anchor': args.anchor,
            'anchor_label': anchor_info.get('label') if anchor_info else None,
            'overlay': args.overlay,
            'preset': args.preset,
        },
    )
    written = write_session(record, session_path)
    commit = record.get('git_commit') or 'unknown'
    dirty = ' (dirty)' if record.get('git_dirty') else ''
    print(f"  🗂️  Session appended to {written} (commit {commit}{dirty})")


def _export_reports(args, results: List[Dict], cfg: Dict) -> None:
    """Write pluggable output formats and the year-by-year CSV (issue #248).

    DP#8/DP#25: pure presentation. Works without pandas so the per-year
    breakdown is reachable in every environment.
    """
    from output_plugins import (
        HtmlReport, JsonReport, TextReport, MarkdownReport,
        write_year_by_year_csv,
    )

    if args.export_csv:
        from output_paths import output_path
        yby_path = output_path("strategy_results_year_by_year.csv")
        n_rows = write_year_by_year_csv(results, yby_path)
        if n_rows:
            print(f"  📁 Year-by-year results exported to {yby_path}")
    if args.html:
        HtmlReport(results, cfg, title="Strategy Optimizer Results").write(args.html)
        print(f"  🌐 HTML: {args.html}")
    if args.json:
        JsonReport(results, cfg, title="Strategy Optimizer Results").write(args.json)
        print(f"  📋 JSON: {args.json}")
    if args.txt:
        TextReport(results, cfg, title="Strategy Optimizer Results").write(args.txt)
        print(f"  📄 Text: {args.txt}")
    if args.md:
        MarkdownReport(results, cfg, title="Strategy Optimizer Results").write(args.md)
        print(f"  📝 Markdown: {args.md}")


if __name__ == "__main__":
    main()