"""The ``superficial_loss`` rule: ITA s.53(1)(c)/(f) anti-avoidance (#141).

A loss realized on a disposition of securities whose property is
re-acquired (by the taxpayer or an AFFILIATED PERSON -- s.251.1, here
subsumed by the household-level non-reg pot) within the 30-day window is
DENIED and added to the repurchased property's ACB under s.53(1)(f) -- not
destroyed. See ``superficial_loss.py`` for the arithmetic and the
annualized-window abstraction (disclosed via model_fidelity).

Position relative to the fold: runs AFTER ``solvency`` (whose forced-
liquidation waterfall is one of the four security-disposition paths whose
signed realized figure can carry a loss) and BEFORE ``capital_loss``, which
adds to the pool only the losses this rule allowed.

One module per government program (DP#10). The registered-sweep contract
tests ``tests/test_issue_584_rules_registry.py`` pin this rule in
``RULE_ORDER`` and require a scenario where it fires.
"""

from __future__ import annotations

from rule_registry import RuleContext, YearWorkingState, rule


@rule('superficial_loss')
def apply_superficial_loss(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #141: deny a superficial loss; defer it into repurchase ACB.

    The year's realized LOSS is ``ws.sale_losses``: what each sale of securities below cost
    recorded, with its owner.

    A purchase denies the part of a loss that it matches (``classify_window``). It is:

    - ``ws.non_reg_alloc``: the year's contribution to the non-registered account;
    - ``ws.principal_sale_proceeds_invested``: the proceeds of the home (#956 bite E);
    - ``ws.forced_withdrawal_reinvested``: what is left of a RRIF or LIF minimum (#140);
    - ``ws.invested_after_growth``: RESP money and the RRSP refund (#140);
    - ``ws.distributions_reinvested``: distributions that bought more of the same, 30 days' worth
      before the sale and after it (#140). Those of the borrowed portfolio aren't counted yet (#437);
    - ``ws.sm_readvanced``: the readvance invested in the borrowed portfolio.

    Sales are made at the price of the end of the year, so a loss held since last year and a
    contribution made before the year's growth are restated at that price, with the change in
    price of the account that sold or bought. An account can't deny more than it still holds.

    What comes back at the very end of the year, from a loss or a minimum tax paid before, is
    compared by ``deny_held_losses``. The price of a sold rental isn't counted yet (#754).

    The cash of the account is neither bought back nor sold at a loss. A dollar that enters or
    leaves the account is the same part cash as the account.

    Identity of property is evaluated by DECLARATION, not by ticker:
    ``ctx.config.superficial_loss_substitute_pairs`` non-empty asserts the
    household's window repurchases are of a declared non-identical
    substitute (e.g. XEQT vs VEQT), so the s.53(1)(c) limb is not met and
    the loss is allowed in its own step. ABSENT a declaration, any
    repurchase in the window is treated as identical -- the conservative
    default (DP#32: absence must not silently grant the favourable
    reading).

    Denied dollars are added to the cost of the account that bought (s.53(1)(f)), so the loss
    comes back at a later sale. The rest of this year's loss is held in
    ``ws.new_superficial_loss_pending`` for next year's purchases.

    ``ws.capital_loss_allowed`` is the rest: the losses, held over or new, that
    are neither denied nor held. The ``capital_loss`` rule adds them to the pool.
    So each loss is allowed, denied or held, exactly once.

    DP#32: with no realized loss and no pending entries the rule writes
    0.0/[] and returns False -- a strict no-op, so the golden invariant is
    unchanged by construction.

    Returns True when the rule denied, pended, or released anything this
    step (an observable effect), False otherwise.
    """
    from superficial_loss import classify_window

    # Each sale's own loss. One sale's gain doesn't cancel another's loss (#140): the end of
    # the year settles both (#828).
    losses = ws.sale_losses
    # The two accounts don't have the same cash share, fee or declared return.
    invested = 1 - ws.non_reg_cash_share
    price = {'non_reg': ws.non_reg_price_factor, 'borrowed': ws.taxable_price_factor}
    opening = [{**loss, 'sold': loss['sold'] * price[loss['account']]}
               for loss in ws.opening_superficial_loss_pending]
    # A home that sells for less than it owes takes money out of the account (#645), and that
    # isn't a purchase.
    bought = {
        'non_reg': invested * (
            ws.non_reg_alloc * ws.non_reg_price_factor + max(0.0, ws.principal_sale_proceeds_invested)
            + ws.forced_withdrawal_reinvested + ws.invested_after_growth),
        'borrowed': ws.sm_readvanced * ws.taxable_price_factor}
    substitutes_declared = bool(ctx.config.superficial_loss_substitute_pairs)
    window = classify_window(
        losses=losses, opening_held=opening, bought=bought,
        # Only an account below zero (#645) has a negative distribution, and that buys nothing.
        bought_evenly={'non_reg': max(0.0, ws.distributions_reinvested) * 30 / 365, 'borrowed': 0.0},
        still_held={'non_reg': invested * max(0.0, ws.new_nonreg_bal), 'borrowed': ws.new_sm_investment},
        substitutes_declared=substitutes_declared, year=ctx.calendar_year)

    def total(of, owner):
        return sum(loss['amount'] for loss in of if loss['owner'] == owner)

    ws.superficial_loss_by_owner = {
        owner: {'realized': total(losses, owner), 'denied': window.denied.get(owner, 0.0),
                'held': total(window.held, owner), 'released': window.released.get(owner, 0.0)}
        for owner in sorted({loss['owner'] for loss in (*losses, *opening)})}
    ws.capital_loss_allowed = {
        owner: (year['realized'] if substitutes_declared else 0.0) + year['released']
        for owner, year in ws.superficial_loss_by_owner.items()}
    ws.new_superficial_loss_pending = window.held

    denied, pended, released = (
        sum(year[figure] for year in ws.superficial_loss_by_owner.values())
        for figure in ('denied', 'held', 'released'))
    ws.superficial_loss_denied = denied
    ws.superficial_loss_acb_added = sum(window.cost_added.values())
    ws.superficial_loss_pended = pended
    ws.superficial_loss_released = released
    ws.new_nonreg_acb += window.cost_added.get('non_reg', 0.0)
    ws.new_sm_cost_basis += window.cost_added.get('borrowed', 0.0)

    return denied > 0.0 or pended > 0.0 or released > 0.0


def deny_held_losses(ws: YearWorkingState, ctx: RuleContext, invested: float) -> None:
    """Issue #828: compare this year's held losses with ``invested`` dollars more, which the
    non-registered account bought after the rule ran."""
    from superficial_loss import classify_window
    held = ws.new_superficial_loss_pending
    if not held or invested <= 0:
        return
    bought = {'non_reg': invested * (1 - ws.non_reg_cash_share)}
    window = classify_window(losses=held, opening_held=[], bought=bought, bought_evenly={'non_reg': 0.0}, still_held=bought,
                             substitutes_declared=False, year=ctx.calendar_year)
    ws.new_superficial_loss_pending = window.held
    for owner, denied in window.denied.items():
        ws.superficial_loss_by_owner[owner]['denied'] += denied
        ws.superficial_loss_by_owner[owner]['held'] -= denied
        ws.superficial_loss_denied += denied
        ws.superficial_loss_acb_added += denied
        ws.superficial_loss_pended -= denied
        ws.new_nonreg_acb += denied
