"""The order of ranked scenarios, owned in one place.

A caller evaluates its scenarios under an objective, hands the result rows to
``rank_results`` and reads the order back. It never sorts, so it cannot choose
another key (DP#22: the household picks the objective, the ranking follows it).

DP#25: optimization layer. It reads result rows and an ``ObjectiveFunction``;
it runs no simulation and formats no output.
"""
import math
from dataclasses import dataclass
from numbers import Real
from typing import Dict, Optional, Sequence, Tuple

from decumulation import UnrankableRowError, ranking_key
from objective import MAX_NET_BENEFIT, ObjectiveFunction


@dataclass(frozen=True)
class RankedRow:
    """One scenario in its place: ``rank`` counts from 1, ``score`` is the
    ranking objective's, ``exhausted`` says retirement spending runs short
    before the horizon, and ``result`` is the caller's own row, untouched.

    ``exhausted`` is not the solvency verdict: a plan that funds its retirement
    spending and leaves another obligation unpaid is ``ruined`` on its
    ``result``, and from one cent on it ranks below every plan that pays (#822)."""
    rank: int
    score: float
    exhausted: bool
    result: Dict


@dataclass(frozen=True)
class Ranking:
    """Scenarios best first, with the objective that ordered them."""
    objective: ObjectiveFunction
    rows: Tuple[RankedRow, ...]


def ranked_by(objective_name: str) -> Optional[str]:
    """The sentence that names what ordered a table of plans, or None for net
    benefit, which has its own column there."""
    if objective_name == MAX_NET_BENEFIT.name:
        return None
    return f"Ranked by {objective_name}: a higher score is better."


def format_score(score: float) -> str:
    """An objective's score, without a unit: some count dollars, others years
    or a probability."""
    return f"{score:,.2f}"


def pays_everything(plan: Dict) -> bool:
    """Whether ``ranking_key`` puts the plan in its first group: it doesn't run short, and
    has no known unpaid bill."""
    return ranking_key(plan, 0.0) == ranking_key({'ruined': False, 'exhausted': False}, 0.0)


def wins_over(plan: Dict, other: Dict) -> Optional[bool]:
    """Whether ``plan`` ranks strictly above ``other``. Equal plans don't. None when both
    run short or leave bills unpaid: neither pays, so neither wins (#822)."""
    if not (pays_everything(plan) or pays_everything(other)):
        return None
    return (ranking_key(plan, plan['objective_score'])
            > ranking_key(other, other['objective_score']))


def score_gap(plan: Dict, other: Dict) -> Optional[float]:
    """How much more ``plan`` scores than ``other``. None when either one runs short or
    leaves bills unpaid, because the amount of such a plan means nothing (#822)."""
    if not (pays_everything(plan) and pays_everything(other)):
        return None
    return plan['objective_score'] - other['objective_score']


def rank_results(results: Sequence[Dict], objective: ObjectiveFunction) -> Ranking:
    """Order evaluated ``results`` under ``objective``.

    ``ranking_key`` decides: plans with no bill known to be unpaid, then plans
    whose retirement spending runs short, then plans that leave bills unpaid.
    Equal plans keep their input order.

    Raises ``UnrankableRowError`` for a row that carries no finite
    ``objective_score``, was scored under another objective, does not say
    whether it is ``exhausted`` or ``ruined``, or is ruined without the total it
    leaves unpaid. A net benefit or a zero never stands in. A plan that was never
    checked isn't refused: it says ``ruined: False`` and ranks as having no unpaid
    bill.
    """
    scored = [(_score(row, objective), row) for row in results]
    ordered = sorted(scored, key=lambda pair: ranking_key(pair[1], pair[0]), reverse=True)
    return Ranking(objective=objective, rows=tuple(
        RankedRow(rank=rank, score=score, exhausted=row['exhausted'], result=row)
        for rank, (score, row) in enumerate(ordered, start=1)))


def _score(row: Dict, objective: ObjectiveFunction) -> float:
    """The row's score, once every fact the ranking reads is known to be there."""
    name = row['label'] if 'label' in row else row.get('strategy', 'unnamed row')
    for fact in ('objective_name', 'objective_score', 'exhausted', 'ruined'):
        if fact not in row:
            raise UnrankableRowError(
                f"Cannot rank {name!r}: the row carries no {fact!r}.")
    if row['objective_name'] != objective.name:
        raise UnrankableRowError(
            f"Cannot rank {name!r}: it was scored under {row['objective_name']!r}, "
            f"and this ranking is under {objective.name!r}.")
    score = row['objective_score']
    if isinstance(score, bool) or not isinstance(score, Real) or not math.isfinite(score):
        raise UnrankableRowError(
            f"Cannot rank {name!r}: its 'objective_score' is {score!r}, "
            f"not a finite number.")
    for verdict in ('exhausted', 'ruined'):
        if not isinstance(row[verdict], bool):
            raise UnrankableRowError(
                f"Cannot rank {name!r}: its {verdict!r} is {row[verdict]!r}, "
                f"not True or False.")
    return score
