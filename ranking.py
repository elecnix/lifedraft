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
from typing import Dict, Sequence, Tuple

from decumulation import ranking_key
from objective import ObjectiveFunction


class UnrankableRowError(ValueError):
    """A result row lacks a fact its rank depends on (DP#32)."""


@dataclass(frozen=True)
class RankedRow:
    """One scenario in its place: ``rank`` counts from 1, ``score`` is the
    ranking objective's, ``exhausted`` says retirement spending runs short
    before the horizon, and ``result`` is the caller's own row, untouched.

    ``exhausted`` is not the solvency verdict: a plan that funds its retirement
    spending and leaves another obligation unpaid is ``ruined`` on its
    ``result``, and that does not change its place."""
    rank: int
    score: float
    exhausted: bool
    result: Dict


@dataclass(frozen=True)
class Ranking:
    """Scenarios best first, with the objective that ordered them."""
    objective: ObjectiveFunction
    rows: Tuple[RankedRow, ...]


def rank_results(results: Sequence[Dict], objective: ObjectiveFunction) -> Ranking:
    """Order evaluated ``results`` under ``objective``.

    Higher scores rank first, a plan whose retirement spending runs short ranks
    below every plan whose spending does not, and equal scores keep their input
    order.

    Raises ``UnrankableRowError`` for a row that carries no finite
    ``objective_score``, was scored under another objective, or does not say
    whether it is ``exhausted``. A net benefit or a zero never stands in.
    """
    scored = [(_score(row, objective), row) for row in results]
    ordered = sorted(scored, key=lambda pair: ranking_key(pair[1], pair[0]), reverse=True)
    return Ranking(objective=objective, rows=tuple(
        RankedRow(rank=rank, score=score, exhausted=row['exhausted'], result=row)
        for rank, (score, row) in enumerate(ordered, start=1)))


def _score(row: Dict, objective: ObjectiveFunction) -> float:
    """The row's score, once every fact the ranking reads is known to be there."""
    name = row['label'] if 'label' in row else row.get('strategy', 'unnamed row')
    for fact in ('objective_name', 'objective_score', 'exhausted'):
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
    if not isinstance(row['exhausted'], bool):
        raise UnrankableRowError(
            f"Cannot rank {name!r}: its 'exhausted' is {row['exhausted']!r}, "
            f"not True or False.")
    return score
