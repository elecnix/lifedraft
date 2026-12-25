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
is what the planned withdrawals left unpaid, and ``spending_unpaid`` (issue #805)
is the part of it that nothing else paid. This module folds a whole trajectory's
``YearResult`` list into the few facts a household actually needs to hear --
*did the money run out, when, and by how much* -- so the reporting layer and
the optimizer can surface them as DATA, never by raising (issue #657's
``except Exception: score = -inf`` would swallow an exception and rank a
bankrupt plan as merely a bad one).

Pure fold (DP#3), duck-typed over ``YearResult`` attributes rather than
importing the dataclass, so this module stays free of any dependency on
``simulation_config`` (DP#25: dependencies point inward -- this is the inner
layer and must not reach back out). Mirrors ``liquidation_waterfall
.summarize_solvency`` (#679): solvency counts every bill the year left unpaid,
and this counts the part that is retirement spending. So a trajectory that hits
this one hits both, and a trajectory can hit solvency alone.
"""

from typing import Dict, List, Sequence

# Dollars of missing retirement spending that count as rounding, where a gap is
# recorded and where a later sale closes it.
SPENDING_GAP_ROUNDING = 1.0


def summarize_drawdown_shortfall(results: Sequence) -> Dict:
    """Fold a trajectory's ``YearResult`` list into the decumulation-shortfall
    facts a household needs (issue #707).

    Returns::

        {
          'engaged':            bool,   # any year asked for a drawdown (target > 0)
          'exhausted':          bool,   # any year left retirement spending unpaid
          'first_shortfall_year': int | None,   # YearResult.year of the first shortfall
          'first_shortfall_gap':  float,        # that year's spending_unpaid
          'shortfall_years':    int,            # count of years with a shortfall
          'total_unmet':        float,          # sum of spending_unpaid across the trajectory
          'paid_otherwise':     list,           # years whose gap something else paid, see ``_paid_otherwise``
        }

    ``engaged`` is False when no year ever requested a drawdown (the household
    never retired within the horizon, or supplied no ``spending_target``): the
    module never ran, and a caller that prints "0 shortfall years" for an
    un-engaged run would be reporting the most dangerous falsehood this
    codebase exists to prevent (DP#32), so the flag is returned first and the
    caller must branch on it -- exactly as ``summarize_solvency`` does for the
    cash-flow identity.

    **What ``exhausted`` and ``total_unmet`` count (issue #805).** Every year of
    ``results`` is folded the same way, the final projected year included. A year
    counts when its ``spending_unpaid`` is positive: the planned withdrawals didn't
    cover the retirement spending target, and nothing else had by the time of the
    yearly cash check. That check counts all the money of the year, such as a
    property sale, a gift, the emergency reserve, a deposit or a line of credit. The planned
    withdrawals run before some of it exists, so what they leave
    (``drawdown_shortfall``) is a figure, never a verdict. ``paid_otherwise`` lists
    the years when other money paid for it.

    **Against the solvency summary** (``liquidation_waterfall.summarize_solvency``):

    * ``exhausted`` implies ``ruined`` in the same year, and ``total_unmet`` is at
      most ``uncovered_shortfall``, which counts every bill.
    * ``ruined`` without ``exhausted``: the spending was paid, and something else
      wasn't, such as a debt, a purchase, a dated expense or a fee.

    When spending and a debt are both short and only one can be paid, spending
    counts as the unpaid one, up to the amount that the withdrawals left. Nobody
    can say which of the two the money paid, and a mark must not go away because a
    debt was unpaid as well.

    One case is left out on purpose. When savings outside the declared withdrawal
    order could have paid the whole gap, ``drawdown_shortfall`` is 0 for that year. If
    a debt then stays unpaid, the year is ``ruined`` but not ``exhausted``, as before
    issue #805.
    """
    if not results:
        return {
            'engaged': False, 'exhausted': False,
            'first_shortfall_year': None, 'first_shortfall_gap': 0.0,
            'shortfall_years': 0, 'total_unmet': 0.0, 'paid_otherwise': [],
        }

    engaged = any(getattr(r, 'drawdown_net_target', 0.0) > 0 for r in results)
    shortfall_rows = [r for r in results if getattr(r, 'spending_unpaid', 0.0) > 0]
    first = shortfall_rows[0] if shortfall_rows else None

    return {
        'engaged': engaged,
        'exhausted': bool(shortfall_rows),
        # `year` is the 1-indexed relative offset the engine stamps on each
        # YearResult (see simulation_state), not a calendar year -- the caller
        # labels it, mirroring summarize_solvency's first_shortfall_year.
        'first_shortfall_year': getattr(first, 'year', None) if first else None,
        'first_shortfall_gap': getattr(first, 'spending_unpaid', 0.0) if first else 0.0,
        'shortfall_years': len(shortfall_rows),
        'total_unmet': sum(getattr(r, 'spending_unpaid', 0.0) for r in results),
        'paid_otherwise': _paid_otherwise(results),
    }


def _paid_otherwise(results: Sequence) -> List[Dict]:
    """The years when the planned withdrawals fell short and other money paid some of
    the gap or all of it (issue #805): ``year``, ``gap``, ``paid``, and what the
    cash check drew in that year. A gap that savings outside the withdrawal order
    could pay in full is never recorded, so its year isn't listed.

    ``drawn`` is the cash check's own list, source by source, after tax:
    living on credit isn't the same news as living on a sale. It can be more than
    ``paid``, because it also paid the year's other bills, or the OAS that a sale makes
    someone give back. When ``drawn`` is empty, the money was already in the year's
    cash, as a refundable credit is.

    ``property_sale`` is what a property sold that year added to the investments that
    the check then sold. It is 0 when the check sold none. The home isn't counted:
    its sale comes before the planned withdrawals, so they already used the money."""
    years = []
    for r in results:
        gap = getattr(r, 'drawdown_shortfall', 0.0)
        paid = gap - getattr(r, 'spending_unpaid', 0.0)
        if paid <= 1e-6:
            continue
        drawn: Dict[str, float] = {}
        for event in r.forced_liquidation_events:
            source = event['source']
            drawn[source] = event['net_proceeds'] + (drawn[source] if source in drawn else 0.0)
        years.append({
            'year': r.year, 'gap': gap, 'paid': paid, 'drawn': drawn,
            'property_sale': max(0.0, r.sale_proceeds_invested) if 'non_reg' in drawn else 0.0})
    return years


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
            'shortfall_years': 0, 'total_unmet': 0.0, 'paid_otherwise': [],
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

def ranking_key(r: Dict, score: float):
    """Sort key for ranking scenario result dicts (issue #707): a trajectory
    that exhausted its assets before the horizon always sorts BELOW one that
    did not, regardless of headline score -- because a bankrupt plan and a
    solvent plan are not comparable on terminal net worth, and ranking them
    side by side on a single score is exactly how a bankrupt plan wins.

    Use with ``reverse=True``: the key is ``(not_exhausted, score)`` so a
    non-exhausted trajectory (1) outranks an exhausted one (0), and within
    each group the higher score ranks first. The numeric score itself is
    NOT mutated -- it remains the ledger fact the household is owed (DP#32:
    the figure is reported honestly, just no longer crowned the winner when
    the trajectory that produced it went bankrupt).

    A result dict that carries no ``'exhausted'`` flag (a synthetic/older
    row) is treated as not-exhausted, so this key is a safe drop-in for the
    bare ``key=lambda r: r.get('net_benefit', 0)`` it replaces.
    """
    exhausted = bool(r is not None and isinstance(r, dict)
                     and r.get('exhausted', False))
    return (0 if exhausted else 1, score)
