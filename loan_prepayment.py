"""Declared repayments of loan principal (issue #513), as pure functions.

``SimulationConfig.loan_prepayments`` holds the household's declared
prepayments. Two places in the fold read them and must agree, so the arithmetic
has one spelling here (DP#9): the contribution step carves a ``savings``
prepayment out of its year's savings (:func:`carve_from_savings`), and the
``loan_prepayment`` rule reduces the target's balance by the same dollars
(:func:`due_in_year`).
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Tuple


def due_in_year(prepayments: List[Dict], calendar_year: int) -> List[Dict]:
    """The declared prepayments whose date falls in ``calendar_year``."""
    return [p for p in prepayments
            if date.fromisoformat(p['on']).year == calendar_year]


def carve_from_savings(savings: float, prepayments: List[Dict],
                       calendar_year: int) -> Tuple[float, float]:
    """``(savings left to invest, dollars repaid from savings)`` for the year.

    Money is redirected, never created: the repaid dollars leave the savings
    the strategy would have allocated. A prepayment larger than the year's
    savings raises, naming it -- the shortfall is never silently clamped to
    what happens to be available (DP#32)."""
    total = 0.0
    for pre in due_in_year(prepayments, calendar_year):
        if pre['source'] != 'savings':
            raise ValueError(
                f"loan prepayment {pre['id']!r} has source {pre['source']!r}; "
                f"only 'savings' is priced (the contract boundary refuses the "
                f"others, so this is a wiring bug)")
        total += pre['amount']
    if total > 0 and total > savings + 1e-9:
        names = [p['id'] for p in due_in_year(prepayments, calendar_year)]
        raise ValueError(
            f"loan prepayment(s) {names} repay {total:,.2f} from savings in "
            f"{calendar_year}, but the household saves only {savings:,.2f} that "
            f"year. Lower the amount or the savings rate; the engine will not "
            f"clamp the repayment to what is available.")
    return savings - total, total
