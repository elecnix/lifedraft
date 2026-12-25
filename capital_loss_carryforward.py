"""Issue #140: the capital-loss carry-forward ledger.

A realized capital LOSS (a disposition below ACB) is recorded here in
TAXABLE-BASIS dollars -- the includable fraction -- and carried forward to
shelter a later capital gain. It NEVER deducts against ordinary income.

The pool falls only when it lowered a tax. Some sales use past losses in their price. At the
end of the year, ``losses_to_use`` says what each adult's losses cover in all (#828).

Carryback is deliberately omitted: this is a forward-only projection.
The pool lives in ``jurisdiction_state['canada']['capital_loss_carryforward']``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Tuple

if TYPE_CHECKING:
    from countries.canada.withdrawal_tax import Income


def losses_to_use(income: 'Income', this_year: float, past: float) -> Tuple[float, float]:
    """How much of one adult's losses lowers this year's taxable gains: this year's losses, then
    past ones. Every amount is the taxable part.

    A loss of the year comes off the year's gains first, even when no tax is left to lower.
    A past loss is only used where income is left to tax, and what is left waits (CRA guide
    T4037). ``income`` must not hold any past loss yet."""
    now = min(this_year, income.taxable_gains)
    left = income.plus('taxable_gains', -now)
    return now, min(past, left.taxable_gains, left.besides_oas)


def settle_year(opening_pool: float, used: float, added: float) -> float:
    """The pool at the end of the year. Every amount is in taxable-basis dollars.

    Args:
        opening_pool: the pool entering the year.
        used: what covered this year's gains, from the pool or from ``added``.
        added: the losses that became usable this year.

    Raises:
        ValueError: on a negative amount, or when the sales used more than the
            pool held -- the pricing layer invented a shelter (DP#32).
    """
    for name, amount in (('pool', opening_pool), ('used', used), ('added', added)):
        if amount < 0:
            raise ValueError(f"capital-loss carry-forward: {name} is negative ({amount!r})")
    if used > opening_pool + added + 0.005:
        raise ValueError(
            f"capital-loss carry-forward: this year's sales used {used!r} of "
            f"losses of {opening_pool + added!r}")
    return max(0.0, opening_pool + added - used)
