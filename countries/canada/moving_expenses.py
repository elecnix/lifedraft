"""Issue #376: the moving-expense deduction (ITA s.62 / TA s.348).

An individual who moves at least 40 km to start a job, a business, or
full-time post-secondary studies may deduct eligible moving costs against
INCOME EARNED AT THE NEW LOCATION in the year of the move. The deduction is
capped at that income, and the unused balance carries forward to later years
(CRA line 21900, Quebec TP-1 line 228).

Two design decisions worth stating plainly, because both are places where the
engine has less information than the statute does.

**The cap is the member's earned income for the year, not their new-location
income.** The statute caps the deduction at employment and self-employment
income earned *at the new location*; this engine has no notion of where work is
performed. Earned income is an UPPER BOUND on the statutory cap, so it can
permit MORE deduction than the statute would. For a student it can permit less:
the statute also allows the deduction against taxable scholarships and research
grants, which the engine does not count as earned income.

**The 40 km test is the taxpayer's to assert.** Distance is not a quantity the
engine holds: it does not know either endpoint's geography. The declaration is
therefore that the move QUALIFIED, and the schema says so -- a claim is an
assertion of eligibility, not a number the engine verified. A household that
declares a move it did not qualify for gets a deduction it should not have,
which is the taxpayer's own input error, not an engine default.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def claimed_moving_expenses(member: Dict[str, Any], sim_year: int) -> float:
    """The moving expenses this member DECLARES for calendar ``sim_year``.

    Reads ``member['moving_expenses']``, a list of ``{year, amount}`` records.
    An absent block is zero. A year with no matching record contributes zero
    rather than the previous year's amount: the deduction is claimed in the
    year of the move, not every year after it.
    """
    records = member.get('moving_expenses')
    if records is None:
        return 0.0
    total = 0.0
    for record in records:
        if record.get('year') == sim_year and record.get('amount') is not None:
            total += float(record['amount'])
    return total


def moving_expense_deduction(
        claimed: float, income: float, carry_forward: float = 0.0
) -> Tuple[float, float]:
    """The deductible amount for one member-year, and what carries forward.

    ``min(claimed + carry_forward, income)`` -- the eligible expenses plus
    anything left unused last year, limited to the income available to shelter
    them. The remainder carries forward, which is what makes the second case of
    the acceptance test work: $30,000 of expenses against $25,000 of income
    deducts $25,000 now and $5,000 next year.

    Returns ``(deduction, remaining_carry_forward)``. Pure (DP#3): a function
    of its three arguments, nothing read off any instance.
    """
    available = claimed + carry_forward
    if available <= 0.0:
        return 0.0, max(carry_forward, 0.0)
    if income <= 0.0:
        # No income to shelter them: the expenses stay carried forward rather
        # than being deducted (and are not lost -- the balance is returned).
        return 0.0, available
    deduction = min(available, income)
    return deduction, available - deduction


def check_moving_expenses_runnable(members: List[Dict[str, Any]],
                                   start_year: int, projection_years: int,
                                   living_costs: Optional[float]) -> None:
    """Refuse a run in which a declared move could change nothing (DP#32)."""
    moves = [(m.get('role'), move) for m in members
             for move in m.get('moving_expenses', [])]
    if not moves:
        return
    last_year = start_year + projection_years - 1
    for role, move in moves:
        if not start_year <= move['year'] <= last_year:
            raise ValueError(
                f"moving_expenses of the {role} is in {move['year']}, outside "
                f"the projection {start_year}-{last_year}; it would never be "
                f"deducted (issue #376, DP#32).")
    if living_costs is None or living_costs <= 0:
        raise ValueError(
            "moving_expenses needs household_budget.annual_living_costs above "
            "0: without a budget the projection does not track after-tax "
            "income every year, so the tax saved could reach nothing "
            "(issue #376, DP#32).")
