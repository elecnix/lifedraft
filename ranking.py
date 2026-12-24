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
from typing import Dict, List, Sequence, Tuple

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

    @property
    def basis(self) -> List[str]:
        """See ``ranking_basis``."""
        return ranking_basis([row.result for row in self.rows])


def ranking_basis(rows: Sequence[Dict]) -> List[str]:
    """What ordered ``rows`` besides their score, as sentences for a reader.

    A report that names a best plan prints them beside it. They say how plans
    that run out of money are ordered (#685), because a score column reads as if
    it had ordered them. Empty when no plan runs out. ``ranking_key`` is the rule
    they state."""
    out = sum(1 for row in rows if row.get('exhausted', False))
    if out == 0:
        return []
    if out == len(rows):
        return ["Every plan here runs out; they are ordered by unpaid retirement "
                "spending, least first."]
    return [f"{out} of these plans run out; they rank last, ordered by unpaid "
            f"retirement spending, least first."]


def unchecked_bills_note() -> str:
    """For a plan whose unpaid obligations the engine had nothing to check
    against, so that silence doesn't read as a pass."""
    return ("Unpaid obligations were not checked. The check needs living costs, a "
            "property purchase, a carrying cost or a dated expense in the document.")


def rank_results(results: Sequence[Dict], objective: ObjectiveFunction) -> Ranking:
    """Order evaluated ``results`` under ``objective``.

    Higher scores rank first. A plan whose retirement spending runs short ranks
    below every plan whose spending does not, and those plans rank by unmet
    spending, the smallest first, before their score. Plans equal on all of that
    keep their input order.

    Raises ``UnrankableRowError`` for a row that carries no finite
    ``objective_score``, was scored under another objective, does not say
    whether it is ``exhausted``, or is and does not say by how much. A net
    benefit or a zero never stands in.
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
    if row['exhausted']:
        summary = row.get('drawdown_shortfall')
        unmet = summary.get('total_unmet') if summary is not None else None
        if isinstance(unmet, bool) or not isinstance(unmet, Real) or not math.isfinite(unmet):
            raise UnrankableRowError(
                f"Cannot rank {name!r}: it runs out of money, and its 'total_unmet' "
                f"is {unmet!r}, not a finite number.")
    return score
