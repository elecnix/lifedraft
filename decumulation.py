"""Decumulation shortfall — the retirement drawdown runs out of money before
the projection horizon ends (issue #707).

This is the founding defect class this repo exists to kill: the engine
silently substitutes zero. A missing input becomes ``0``; an unimplemented
rule becomes a no-op; and here, a bankrupt year becomes just another number.
A plan that exhausts its assets in year 19 of a 45-year horizon completed
without complaint and printed a confident terminal estate (``retirement_income
= 44,216`` against a ``205,784`` net target, ``drawdown_net_delivered = 0``,
every account at ``0``), because nothing on ``YearResult`` signalled the gap.

``YearResult.drawdown_shortfall`` (set in ``simulation_rules.apply_retirement_drawdown``)
is the per-year fact: the NET spending gap left unfunded because every
drawable account was exhausted. This module folds a whole trajectory's
``YearResult`` list into the few facts a household actually needs to hear --
*did the money run out, when, and by how much* -- so the reporting layer and
the optimizer can surface them as DATA, never by raising (issue #657's
``except Exception: score = -inf`` would swallow an exception and rank a
bankrupt plan as merely a bad one).

Pure fold (DP#3), duck-typed over ``YearResult`` attributes rather than
importing the dataclass, so this module stays free of any dependency on
``simulation_config`` (DP#25: dependencies point inward -- this is the inner
layer and must not reach back out). Mirrors ``liquidation_waterfall
.summarize_solvency`` (#679): the two shortfalls are distinct -- solvency is
the cash-flow identity against declared ``household_budget.annual_living_costs``,
this is the retirement drawdown against ``retirement.spending_target`` -- and
a trajectory may hit either, both, or neither.
"""

import math
from numbers import Real
from typing import Dict, List, Sequence


def summarize_drawdown_shortfall(results: Sequence) -> Dict:
    """Fold a trajectory's ``YearResult`` list into the decumulation-shortfall
    facts a household needs (issue #707).

    Returns::

        {
          'engaged':            bool,   # any year asked for a drawdown (target > 0)
          'exhausted':          bool,   # any year recorded a drawdown_shortfall
          'first_shortfall_year': int | None,   # YearResult.year of the first shortfall
          'first_shortfall_gap':  float,        # that year's drawdown_shortfall
          'shortfall_years':    int,            # count of years with a shortfall
          'total_unmet':        float,          # sum of drawdown_shortfall across the trajectory
        }

    ``engaged`` is False when no year ever requested a drawdown (the household
    never retired within the horizon, or supplied no ``spending_target``): the
    module never ran, and a caller that prints "0 shortfall years" for an
    un-engaged run would be reporting the most dangerous falsehood this
    codebase exists to prevent (DP#32), so the flag is returned first and the
    caller must branch on it -- exactly as ``summarize_solvency`` does for the
    cash-flow identity.

    **What ``exhausted`` and ``total_unmet`` count (issues #491, #537).** Every
    year of ``results`` is folded the same way, the final projected year
    included: there is no horizon boundary in this fold. A year counts when its
    ``drawdown_shortfall`` is positive, that is when the retirement SPENDING
    TARGET went unfunded and the drawdown could not close the gap with anything
    it could still draw. The unfunded spending is
    ``(drawdown_net_target - drawdown_net_delivered)`` plus the part of the
    forced-RRIF slice netted out of the target that never reached spending
    (#1001), minus the part of that slice the remaining drawable balance
    delivers when it is liquidated and its tax is paid (#537). Before #491 the
    middle term was missing, so a year that ran out on the slice read
    ``exhausted: false``; before #537 the last term was missing, so did a year
    whose leftover balance could not cover the slice it owed.

    These fields are NOT the solvency summary's ``ruined`` /
    ``uncovered_shortfall`` (``liquidation_waterfall.summarize_solvency``), and
    a trajectory may set one without the other, by design:

    * ``ruined`` without ``exhausted``: the spending target was met, and an
      outflow that is NOT retirement spending -- debt service, contributions, a
      property purchase or carrying cost, a dated expense segment, management
      fees -- could not be covered once the waterfall ran dry. The drawdown
      did not run short; the household's other obligations did.
    * ``exhausted`` without ``ruined``: the drawable accounts ran dry, but the
      waterfall covered the gap from a source the drawdown does not draw (the
      emergency reserve or a declared credit facility); or the balance left
      was positive yet could not cover the RRIF slice the year owed (#537), and
      the waterfall paid the rest; or the solvency
      identity never ran in that year (no budget, no declared obligation), so
      nothing was there to mark the year ruined.

    In a year that is both, ``total_unmet`` counts the spending gap only and
    ``uncovered_shortfall`` counts every uncovered outflow, so the second is at
    least the first when nothing but spending was owed. A reader locating a
    sustainable spending level reads ``ruined``; ``exhausted`` answers the
    narrower question "did the drawdown itself run out?".
    """
    if not results:
        return {
            'engaged': False, 'exhausted': False,
            'first_shortfall_year': None, 'first_shortfall_gap': 0.0,
            'shortfall_years': 0, 'total_unmet': 0.0,
        }

    engaged = any(getattr(r, 'drawdown_net_target', 0.0) > 0 for r in results)
    shortfall_rows = [r for r in results if getattr(r, 'drawdown_shortfall', 0.0) > 0]
    first = shortfall_rows[0] if shortfall_rows else None

    return {
        'engaged': engaged,
        'exhausted': bool(shortfall_rows),
        # `year` is the 1-indexed relative offset the engine stamps on each
        # YearResult (see simulation_state), not a calendar year -- the caller
        # labels it, mirroring summarize_solvency's first_shortfall_year.
        'first_shortfall_year': getattr(first, 'year', None) if first else None,
        'first_shortfall_gap': getattr(first, 'drawdown_shortfall', 0.0) if first else 0.0,
        'shortfall_years': len(shortfall_rows),
        'total_unmet': sum(getattr(r, 'drawdown_shortfall', 0.0) for r in results),
    }


def worst_drawdown_shortfall(scenario_results: Sequence) -> Dict:
    """Across a ranked list of scenario result dicts (each carrying a
    ``'drawdown_shortfall'`` summary from ``summarize_drawdown_shortfall``),
    the one that exhausts earliest -- the fact a run-wide caveat must name.

    Returns the summary dict of the earliest-exhausting scenario that is
    actually exhausted, or an all-False summary when none are. "Earliest"
    beats "largest gap": a plan that runs out in year 19 is a worse answer
    to "can I retire?" than one that runs out in year 40 with a bigger final
    gap, regardless of the gap's size.

    DP#32: a scenario whose drawdown was never engaged is NOT collapsed into
    "not exhausted" -- it is absent from this comparison, because a run that
    never retired has not been found SAFE, it has not been CHECKED.
    """
    exhausted = [
        r for r in scenario_results
        if shortfall_of(r) is not None
        and shortfall_of(r).get('exhausted')
    ]
    if not exhausted:
        return {
            'engaged': False, 'exhausted': False,
            'first_shortfall_year': None, 'first_shortfall_gap': 0.0,
            'shortfall_years': 0, 'total_unmet': 0.0,
        }
    earliest = min(
        exhausted,
        key=lambda r: (r['drawdown_shortfall'].get('first_shortfall_year')
                       if r['drawdown_shortfall'].get('first_shortfall_year') is not None
                       else float('inf')))
    return earliest['drawdown_shortfall']


def shortfall_of(r):
    """The ``drawdown_shortfall`` summary on a scenario result dict, or None
    when the row carries none (an older/synthetic row). Explicit absence test,
    not ``.get(k) or {}`` (DP#32: a present-but-empty dict is a value, not an
    absence to overwrite)."""
    if not isinstance(r, dict):
        return None
    ds = r.get('drawdown_shortfall')
    return ds if ds is not None else None

class UnrankableRowError(ValueError):
    """A result row lacks a fact its rank depends on (DP#32)."""


#: A plan leaves bills unpaid from this total on. The engine calls a year ruined
#: from 0.000001, and rounding must not decide a rank. This limit is compared,
#: never rounded.
UNPAID_FROM = 0.01


def _unpaid_bills(r: Dict) -> float:
    """The total a ruined plan leaves unpaid, or 0.0 when nothing is known to be."""
    if not r.get('ruined', False):
        return 0.0
    solvency = r.get('solvency')
    unpaid = solvency.get('uncovered_shortfall') if isinstance(solvency, dict) else None
    if isinstance(unpaid, bool) or not isinstance(unpaid, Real) or not math.isfinite(unpaid):
        name = r['label'] if 'label' in r else r.get('strategy', 'unnamed row')
        raise UnrankableRowError(
            f"Cannot rank {name!r}: it leaves bills unpaid, and its "
            f"'uncovered_shortfall' is {unpaid!r}, not a finite number.")
    return unpaid if unpaid >= UNPAID_FROM else 0.0


def ranking_key(r: Dict, score: float):
    """Sort key for ranking scenario result dicts, to use with ``reverse=True``
    (issues #707, #822). What a plan fails to pay decides before its score:

    1. Plans with no bill known to be unpaid, the highest score first.
    2. Plans whose planned withdrawals run short (``exhausted``) while no unpaid
       bill is known, the highest score first. The yearly check can still pay that
       gap afterwards, or not run at all. #648 and #805 together make this group
       unreachable, and #805 removes it.
    3. Plans that leave bills unpaid (``ruined``), the smallest total first, to
       the cent, then the highest score. A plan that also runs short belongs here.

    A plan that can't pay and one that can are not comparable on terminal net
    worth, and a single score is how a bankrupt plan wins. The score itself is
    not changed (DP#32: the figure is still reported).

    What counts when the unpaid bills aren't known:

    * A plan that was never checked says ``ruined: False``. It ranks as if it had
      no unpaid bill, in group 1, or in group 2 when its withdrawals run short.
    * A row without ``ruined`` ranks the same way here, and one without
      ``exhausted`` counts as not running short. ``ranking.rank_results`` refuses
      both.
    * A ruined plan without its total raises ``UnrankableRowError``, because a
      zero would rank it first of its group.
    """
    unpaid = _unpaid_bills(r)
    if unpaid:
        return (0, -round(unpaid, 2), score)
    return (1 if r.get('exhausted', False) else 2, 0.0, score)
