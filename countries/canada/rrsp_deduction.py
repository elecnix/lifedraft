"""RRSP contribution timing: the earliest tax year a contribution may be
deducted in (issue #522).

A contribution's DEDUCTION need not be claimed in the year it was made: the
unclaimed amount carries forward indefinitely (ITA s.146(5), Schedule 7). What
the DATE decides is the earliest year the claim may land in -- ITA s.146(5)
lets a contribution made during the first 60 days of a year be deducted against
the year before, and permits nothing earlier. So a contribution made on
January 30 belongs to the earlier tax year; one made in August does not.

The window belongs to the contribution's DATE, not to the account it landed in
and not to the room grant's ``as_of``: the same January 30 money is deductible
a year earlier whether it bought one fund or another. ``people[].room.rrsp.
undeducted_contributions`` now carries that date (#522); an undated declaration
has no earliest year to compute, and the caller must SAY it assumed rather than
pick one silently (DP#32).

The last day of the window is the 60th day after year end: March 1 in a common
year, February 29 in a leap year. CRA extends the deadline to the next business
day when the 60th day falls on a weekend; that extension is NOT modelled here,
because it needs a holiday calendar and would move a claim by up to two days
for a reason this engine cannot state. A household that contributed on such a
day states ``contributed_on`` and gets the statutory span (DP#13: never invent
a rule to look accommodating).

Sources:
    ITA s.146(5) -- the RRSP deduction, including the first-60-days rule.
    https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/rrsps-related-plans/contributing-a-rrsp-prpp/questions-answers-about-contributing-rrsp.html

DP#10: one module per government program; this is the RRSP deduction's own
timing rule, not a general date utility.
"""

from __future__ import annotations

from datetime import date as _date

#: Days after the end of a year during which a contribution may still be
#: deducted against that year (ITA s.146(5): "the first 60 days").
RRSP_DEDUCTION_WINDOW_DAYS = 60


def _contribution_date(contributed_on: str) -> _date:
    """Parse ``contributed_on`` as a full ISO date, refusing loudly.

    The composed schema declares ``format: date``, but the validator that
    guards the contract boundary (``contract_schema.validate_contract``) runs
    WITHOUT a format checker, so an unparseable date reaches this module. It
    must therefore fail here, naming the field -- a date silently read as
    ``None`` would put the contribution in the earliest year, which is exactly
    the assumption #522 exists to stop making silently.
    """
    if not isinstance(contributed_on, str) or not contributed_on:
        raise ValueError(
            "rrsp_deduction: contributed_on must be a non-empty YYYY-MM-DD "
            f"string, got {contributed_on!r} (issue #522).")
    try:
        return _date.fromisoformat(contributed_on)
    except ValueError as exc:
        raise ValueError(
            f"rrsp_deduction: contributed_on {contributed_on!r} is not a "
            f"YYYY-MM-DD date (issue #522).") from exc


def _within_window(day: _date) -> bool:
    """Whether ``day`` is one of the first 60 days of its own year (day 1 is
    January 1, so day 60 is March 1 in a common year, February 29 in a leap
    year)."""
    return day.timetuple().tm_yday <= RRSP_DEDUCTION_WINDOW_DAYS


def is_within_first_60_days(contributed_on: str) -> bool:
    """Whether the contribution fell in the first 60 days of its own year.

    Raises ``ValueError`` on a missing or unparseable date.
    """
    return _within_window(_contribution_date(contributed_on))


def first_deduction_year(contributed_on: str) -> int:
    """The earliest tax year this contribution may be deducted in.

    The year it was made, or the year before when it fell inside the first-60-
    day window. Never earlier: the carry-forward runs forwards only, so a
    claim dated before this year would claim money that had not arrived yet
    (issue #522 -- the defect this function exists to prevent).

    Raises ``ValueError`` on a missing or unparseable date, never defaults.
    """
    day = _contribution_date(contributed_on)
    return day.year - 1 if _within_window(day) else day.year
