"""Federal non-capital loss carry-forward (issue #570, ITA s.111(1)(a)).

When a year's deductible charges exceed the taxable income they can reduce, the
unused federal deduction is not worth zero: it is a non-capital loss that can be
carried forward twenty years (ITA s.111(1)(a)). This module keeps that balance as
dated vintages so a later year can use the oldest loss first and an expired loss
is reported rather than silently discarded.

Scope is deliberately FEDERAL and FORWARD only:

* Quebec's investment-expense carry-forward (TA s.336.0.1, TP-1 Schedule L) is a
  separate provincial mechanism. ``quebec_deduction`` continues to own it; this
  ledger is never used as a substitute for that provincial balance.
* The three-year carryback is not representable from the input contract: the
  snapshot does not carry the taxable-income history of the years before it, so
  there is nothing against which to settle a retroactive claim.

Pure arithmetic only (DP#3): the fold carries the returned ``closing`` ledger in
``jurisdiction_state['canada']`` and the ``sm_interest`` rule decides which
income capacity a year offers. Same inputs always produce the same settlement.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

# ITA s.111(1)(a): a loss from year Y remains claimable through Y+20 inclusive.
FEDERAL_NON_CAPITAL_LOSS_CARRYFORWARD_YEARS = 20

LossEntry = dict[str, float]


@dataclass(frozen=True)
class NonCapitalLossSettlement:
    """One year's settlement of current charges and opening loss vintages."""

    current_used: float
    prior_used: float
    created: float
    expired: float
    closing: list[LossEntry]


def settle_year(opening: Sequence[LossEntry], current_year: int,
                current_deduction: float, taxable_income: float,
                carryforward_years: int =
                FEDERAL_NON_CAPITAL_LOSS_CARRYFORWARD_YEARS,
                ) -> NonCapitalLossSettlement:
    """Settle one year of the federal non-capital loss ledger.

    The current year's deduction is used first. Opening losses then consume only
    the income capacity left after it, oldest vintage first. Any current excess
    becomes a new dated loss; any opening vintage older than
    ``carryforward_years`` is reported in ``expired`` and removed.

    Args:
        opening: entries ``{'year': int, 'amount': positive dollars}`` carried
            into the year. Entries from a future year are refused: a projection
            cannot have seen a loss that has not happened.
        current_year: calendar year being settled; the vintage of a new loss.
        current_deduction: this year's deductible charges before any income cap.
        taxable_income: income capacity available to absorb deductions this
            year. It must be non-negative; a floor belongs to the caller's tax
            model, not to a ledger that would otherwise invent a negative loss.
        carryforward_years: statutory forward window (20 by default, ITA
            s.111(1)(a)); exposed so the boundary is testable as data.

    Returns:
        ``NonCapitalLossSettlement`` with the current and prior dollars used,
        the new loss created, the expired loss, and the closing ledger.

    Raises:
        ValueError: on a negative deduction or income, a malformed entry, a
            non-positive loss, or a future vintage (DP#32: never coerce an
            impossible ledger to zero).
    """
    if not math.isfinite(current_deduction) or current_deduction < 0.0:
        raise ValueError(
            f"federal non-capital loss: current_deduction must be >= 0 and "
            f"finite, got {current_deduction!r}")
    if not math.isfinite(taxable_income) or taxable_income < 0.0:
        raise ValueError(
            f"federal non-capital loss: taxable_income must be >= 0 and "
            f"finite, got {taxable_income!r}")
    if carryforward_years < 0:
        raise ValueError(
            f"federal non-capital loss: carryforward_years must be >= 0, got "
            f"{carryforward_years!r}")

    live: list[LossEntry] = []
    expired = 0.0
    for entry in opening:
        if not isinstance(entry, dict) or 'year' not in entry \
                or 'amount' not in entry:
            raise ValueError(
                f"federal non-capital loss: malformed entry {entry!r} -- "
                f"expected {{'year': int, 'amount': float}}")
        vintage = entry['year']
        amount = entry['amount']
        if not isinstance(vintage, int) or isinstance(vintage, bool):
            raise ValueError(
                f"federal non-capital loss: entry year must be an int, got "
                f"{vintage!r}")
        if not isinstance(amount, (int, float)) or isinstance(amount, bool):
            raise ValueError(
                f"federal non-capital loss: entry amount must be numeric, got "
                f"{amount!r}")
        if not math.isfinite(amount) or amount <= 0.0:
            raise ValueError(
                f"federal non-capital loss: entry amount must be positive and "
                f"finite, got {amount!r}")
        if vintage > current_year:
            raise ValueError(
                f"federal non-capital loss: entry {entry!r} is from a FUTURE "
                f"year ({current_year}) -- a projection cannot carry a loss "
                f"that has not happened")
        if current_year - vintage > carryforward_years:
            expired += float(amount)
        else:
            live.append({'year': vintage, 'amount': float(amount)})

    current_used = min(float(current_deduction), float(taxable_income))
    room = float(taxable_income) - current_used
    prior_used = 0.0
    closing: list[LossEntry] = []
    for entry in sorted(live, key=lambda item: item['year']):
        taken = min(entry['amount'], room)
        prior_used += taken
        room -= taken
        remainder = entry['amount'] - taken
        if remainder > 0.0:
            closing.append({'year': entry['year'], 'amount': remainder})

    created = float(current_deduction) - current_used
    if created > 0.0:
        closing.append({'year': current_year, 'amount': created})

    return NonCapitalLossSettlement(
        current_used=current_used,
        prior_used=prior_used,
        created=created,
        expired=expired,
        closing=closing,
    )
