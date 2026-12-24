"""Declared repayments of loan principal (issue #513), as pure functions.

``SimulationConfig.loan_prepayments`` holds the household's declared
prepayments. Three places in the engine read them and must agree, so the
arithmetic has one spelling here (DP#9): the contribution step carves a
``savings`` prepayment -- and, since #549, a savings-funded declared
contribution to any destination -- out of its year's savings
(:func:`carve_from_savings`), the ``loan_prepayment`` rule reduces the target's
balance by the same dollars (:func:`due_in_year`), and a mortgage target lands
in the amortization schedule as dated lump sums (:func:`mortgage_lump_sums`).
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Tuple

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


def mortgage_lump_sums(prepayments: List[Dict], start_year: int) -> Dict[int, List[Dict]]:
    """``{month index: [prepayment, ...]}`` for the amortization schedule.

    Each prepayment aimed at the mortgage travels with its own ``id`` and
    ``amount`` so the schedule can price its penalty against the year's shared
    allowance and report the penalty back per id (issue #113). Its month is
    counted from January of ``start_year`` (the schedule's own month 0).
    """
    lumps: Dict[int, List[Dict]] = {}
    for pre in prepayments:
        if pre['target_kind'] != 'mortgage':
            continue
        on = date.fromisoformat(pre['on'])
        month = (on.year - start_year) * 12 + on.month - 1
        lumps.setdefault(month, []).append({
            'id': pre['id'], 'amount': pre['amount'], 'on': pre['on'],
            'remaining_term_months': pre.get('remaining_term_months'),
        })
    return lumps


def carve_from_savings(savings: float, prepayments: List[Dict],
                       calendar_year: int,
                       contributions: Optional[List[Dict]] = None,
                       *, mortgage_penalties: Optional[Dict[str, float]] = None
                       ) -> Tuple[float, float]:
    """``(savings left to invest, cash redirected from savings)`` for the year.

    Money is redirected, never created: savings-funded loan repayments and
declared contributions (#549) -- plus a mortgage repayment's schedule-priced
prepayment penalty -- leave the savings the strategy would have allocated. The total is checked
ONCE across both lists, so two declarations cannot each fit inside the savings
while their sum exceeds it. A shortfall raises, naming every declaration: it
is never silently clamped (DP#32). A ``non_reg`` prepayment is funded by a sale
and an ``external`` contribution arrives as a matching inflow, so neither takes
anything from savings."""
    total = 0.0
    names = []
    for pre in due_in_year(prepayments, calendar_year):
        if pre['source'] not in PRICED_SOURCES:
            raise ValueError(
                f"loan prepayment {pre['id']!r} has source {pre['source']!r}; "
                f"only {PRICED_SOURCES} are priced (the contract boundary "
                f"refuses the others, so this is a wiring bug)")
        if pre['source'] == 'savings':
            penalty = 0.0
            if pre['target_kind'] == 'mortgage':
                if pre['amount'] > 0 and (mortgage_penalties is None
                                          or pre['id'] not in mortgage_penalties):
                    raise ValueError(
                        f"mortgage prepayment {pre['id']!r} has no priced "
                        f"penalty in {calendar_year}; the savings carve would "
                        f"take the principal without the penalty the schedule "
                        f"charged (issue #113, DP#32).")
                penalty = (0.0 if mortgage_penalties is None
                           else mortgage_penalties.get(pre['id'], 0.0))
            total += pre['amount'] + penalty
            names.append(pre['id'])
    for entry in contributions or ():
        if entry['year'] != calendar_year:
            continue
        if entry['source'] == 'external':
            continue
        if entry['source'] != 'savings':
            raise ValueError(
                f"registered_contributions[{entry['id']!r}] has source "
                f"{entry['source']!r}; only savings and external are priced "
                f"(#549, DP#32).")
        total += entry['amount']
        names.append(entry['id'])
    if total > 0 and total > savings + 1e-9:
        raise ValueError(
            f"declared savings uses {names} require {total:,.2f} from savings "
            f"in {calendar_year}, but the household saves only "
            f"{savings:,.2f} that year. Lower an amount, or fund it with "
            f"source='non_reg' (a loan) or source='external' (an account "
            f"contribution); the engine will not clamp the use to what is "
            f"available.")
    return savings - total, total
