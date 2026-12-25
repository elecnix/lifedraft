"""The ``capital_loss`` rule: the capital-loss carry-forward ledger (issue #140).

A realized capital LOSS must not evaporate: once the ``superficial_loss`` rule
has allowed it, its includable part joins a pool that lowers the tax on later
gains. It NEVER deducts against ordinary income, only against a taxable gain.

A planned withdrawal and the emergency sale use past losses in their price. A property sale, a
loan prepayment, the sale of the borrowed portfolio and a sale that pays home-equity interest
are taxed on their whole gain. This rule then compares the year's tax with and without the
losses, and gives back the difference (#828).

Carryback is deliberately out of scope: this is a forward-only projection.

One module per government program (DP#10). Runs AFTER ``superficial_loss``,
which decides which losses are allowed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict

from rule_registry import RuleContext, YearWorkingState, rule
from rules_disposition import with_rent
from rules_drawdown import income_so_far
from rules_retirement_income import record_sale_income, record_withdrawal_tax, tax_of_the_year
from rules_solvency import pay_unpaid_bills
from rules_superficial_loss import deny_held_losses

if TYPE_CHECKING:
    from countries.canada.withdrawal_tax import Income


@rule('capital_loss')
def apply_capital_loss(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #140: close the year's pool of capital losses, one for each adult.

    Some sales used past losses in their price (``ws.cg_loss_offset_used``). The rest of the
    tax that the losses lower is refunded here (#828).

    Reads ``ws.capital_loss_allowed`` (raw dollars of loss allowed this year).
    DP#25: the pool primitive is imported lazily inside the body. DP#20: the
    inclusion rate is the config-supplied year value, never hardcoded. With an
    empty pool and no loss, everything stays 0.0 (DP#32).

    Returns True when the pool was used or leaves the year non-empty.
    """
    from capital_loss_carryforward import losses_to_use, settle_year

    inclusion = ctx.config.capital_gains_inclusion
    if not 0.0 <= inclusion <= 1.0:
        raise ValueError(f"capital-gains inclusion rate out of range: {inclusion!r}")
    owners = sorted({*ws.opening_capital_loss_carryforward, *ws.capital_loss_allowed})
    as_priced, final = {}, {}
    for owner in owners:
        opening = ws.opening_capital_loss_carryforward.get(owner, 0.0)
        added = ws.capital_loss_allowed.get(owner, 0.0) * inclusion
        # A loss held since last year is a past loss: it was realized last year.
        past = opening + ws.superficial_loss_by_owner.get(owner, {'released': 0.0})['released'] * inclusion
        as_priced[owner] = _income_with_rent(ws, ctx, owner)
        gross = as_priced[owner]._replace(losses_carried_forward=0.0)
        now, earlier = losses_to_use(gross, opening + added - past, past)
        final[owner] = gross.plus('taxable_gains', -now).plus('losses_carried_forward', earlier)
        priced = ws.cg_loss_offset_used.get(owner, 0.0)
        # Below zero when a price used a past loss, and a rental's terminal loss then left less
        # income to tax. That part of the past loss waits again.
        settled = now + earlier - priced
        securities = gross.taxable_gains - ws.property_gains_by_owner.get(owner, 0.0)
        ws.capital_loss_settled += min(settled, max(0.0, securities - priced))
        ws.cg_loss_offset_used[owner] = now + earlier
        ws.capital_loss_added[owner] = added
        ws.new_capital_loss_carryforward[owner] = settle_year(
            opening_pool=opening, used=now + earlier, added=added)
    _refund(ws, ctx, as_priced, final)
    return any(ws.new_capital_loss_carryforward.values()) or any(ws.cg_loss_offset_used.values())


def _income_with_rent(ws: YearWorkingState, ctx: RuleContext, role: str) -> 'Income':
    """The income that the year's sales were taxed on. A property's tax counts a retired
    owner's rent, for a gain or a terminal loss. The other sales leave it out (#329)."""
    income = income_so_far(ws, ctx, role)
    if ws.property_gains_by_owner.get(role, 0.0) <= 0 and income.other >= 0:
        return income
    return with_rent(ctx, role, income, ws.sm_interest_deduction if role == 'primary' else 0.0)


def _refund(ws: YearWorkingState, ctx: RuleContext, as_priced: Dict[str, 'Income'],
            final: Dict[str, 'Income']) -> None:
    """Issue #828: give back what the year's sales were charged too much.

    ``as_priced`` is the year as the sales were taxed, with the past losses that they already
    used. ``final`` counts every loss that is allowed. The records of the year then hold the
    final income and the final OAS, for the rules that come after."""
    if as_priced == final:
        return
    from countries.canada.withdrawal_tax import Income, added_tax
    refund = 0.0
    for role, due in added_tax(tax_of_the_year(ws, ctx), final, as_priced).items():
        if due.income_tax < -0.005:
            raise ValueError(f"capital losses: {role}'s sales used past losses that they don't have, "
                             f"which lowered their tax by {-due.income_tax!r}")
        # Never more than the adult was charged this year. It is less than what is due for a
        # retired landlord, whose rent only a property's tax counts (#329).
        tax = min(due.income_tax, ws.withdrawal_tax_by_owner.get(role, 0.0))
        oas = min(due.oas_given_back, ws.oas_taken_back_by_owner.get(role, 0.0))
        refund += tax + oas
        record_withdrawal_tax(ws, {role: -tax})
        if oas:
            ws.oas_income += oas
            ws.oas_taken_back_by_owner[role] -= oas
        record_sale_income(ws, role, Income(
            taxable_gains=final[role].taxable_gains - as_priced[role].taxable_gains,
            losses_carried_forward=(final[role].losses_carried_forward
                                    - as_priced[role].losses_carried_forward)))
    ws.capital_loss_refund = refund
    invested = pay_unpaid_bills(ws, refund)
    ws.new_nonreg_bal += invested
    ws.new_nonreg_acb += invested
    # The refund buys investments, so it can deny a loss that is still held. It can't change
    # itself: it comes from the losses allowed this year, and those are never held ones. A loss
    # allowed this year stays allowed, because a real refund comes with the tax return, in the
    # next year.
    deny_held_losses(ws, ctx, invested)
