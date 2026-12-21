"""Declared repayments of loan principal (issue #513), as pure functions.

``SimulationConfig.loan_prepayments`` holds the household's declared
prepayments. Three places in the engine read them and must agree, so the
arithmetic has one spelling here (DP#9): the contribution step carves a
``savings`` prepayment out of its year's savings (:func:`carve_from_savings`),
the ``loan_prepayment`` rule reduces the target's balance by the same dollars
(:func:`due_in_year`), and a mortgage target lands in the amortization schedule
as dated lump sums (:func:`mortgage_lump_sums`).
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Tuple

#: Sources the engine prices. The contract boundary refuses every other one.
PRICED_SOURCES = ('savings', 'non_reg')


def due_in_year(prepayments: List[Dict], calendar_year: int) -> List[Dict]:
    """The declared prepayments whose date falls in ``calendar_year``."""
    return [p for p in prepayments
            if date.fromisoformat(p['on']).year == calendar_year]


def check_loan_prepayments_runnable(prepayments: List[Dict], start_year: int,
                                    projection_years: int) -> None:
    """Refuse a run whose fold never reaches a declared prepayment.

    The contract boundary refuses a date past the horizon when the horizon is
    dated against the primary. This check holds for every run: it reads the span
    the fold really covers, whoever set it (DP#32)."""
    last_year = start_year + projection_years - 1
    for pre in prepayments:
        if not start_year <= date.fromisoformat(pre['on']).year <= last_year:
            raise ValueError(
                f"loan prepayment {pre['id']!r} is dated {pre['on']}, outside "
                f"the projection {start_year}-{last_year}: it would never be "
                f"applied (issue #513, DP#32).")


def mortgage_lump_sums(prepayments: List[Dict], start_year: int) -> Dict[int, float]:
    """``{month index: dollars}`` for the amortization schedule: every
    prepayment aimed at the mortgage, at its date's month counted from January
    of ``start_year`` (the schedule's own month 0)."""
    lumps: Dict[int, float] = {}
    for pre in prepayments:
        if pre['target_kind'] != 'mortgage':
            continue
        on = date.fromisoformat(pre['on'])
        month = (on.year - start_year) * 12 + on.month - 1
        lumps[month] = lumps.get(month, 0.0) + pre['amount']
    return lumps


def carve_from_savings(savings: float, prepayments: List[Dict],
                       calendar_year: int) -> Tuple[float, float]:
    """``(savings left to invest, cash repaid from savings)`` for the year.

    Money is redirected, never created: the repaid dollars -- and any break
    penalty the repayment costs -- leave the savings the strategy would have
    allocated. A prepayment larger than the year's savings raises, naming it:
    the shortfall is never silently clamped to what happens to be available
    (DP#32). A ``non_reg`` prepayment is funded by a sale instead and takes
    nothing from savings."""
    total = 0.0
    names = []
    for pre in due_in_year(prepayments, calendar_year):
        if pre['source'] not in PRICED_SOURCES:
            raise ValueError(
                f"loan prepayment {pre['id']!r} has source {pre['source']!r}; "
                f"only {PRICED_SOURCES} are priced (the contract boundary "
                f"refuses the others, so this is a wiring bug)")
        if pre['source'] == 'savings':
            total += pre['amount'] + pre['penalty']
            names.append(pre['id'])
    if total > 0 and total > savings + 1e-9:
        raise ValueError(
            f"loan prepayment(s) {names} repay {total:,.2f} from savings in "
            f"{calendar_year}, but the household saves only {savings:,.2f} that "
            f"year. Lower the amount, or fund it with source='non_reg'; the engine "
            f"will not clamp the repayment to what is available.")
    return savings - total, total
