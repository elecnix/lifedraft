"""Issue #140: the capital-loss carry-forward ledger.

A realized capital LOSS (a disposition below ACB) is recorded here in
TAXABLE-BASIS dollars -- the includable fraction -- and carried forward to
shelter a later capital gain. It NEVER deducts against ordinary income.

The pool falls only when it lowered a sale's tax. A sale that paid its full tax
leaves the pool alone, so the loss can still lower a later tax.

Carryback is deliberately omitted: this is a forward-only projection.
The pool lives in ``jurisdiction_state['canada']['capital_loss_carryforward']``.
"""

from __future__ import annotations


def settle_year(opening_pool: float, used: float, added: float) -> float:
    """The pool at the end of the year. Every amount is in taxable-basis dollars.

    Args:
        opening_pool: the pool entering the year.
        used: the part of it that lowered the tax of this year's sales.
        added: the losses that became usable this year.

    Raises:
        ValueError: on a negative amount, or when the sales used more than the
            pool held -- the pricing layer invented a shelter (DP#32).
    """
    for name, amount in (('pool', opening_pool), ('used', used), ('added', added)):
        if amount < 0:
            raise ValueError(f"capital-loss carry-forward: {name} is negative ({amount!r})")
    if used > opening_pool + 0.005:
        raise ValueError(
            f"capital-loss carry-forward: this year's sales used {used!r} of a "
            f"pool that held {opening_pool!r}")
    return max(0.0, opening_pool - used) + added
