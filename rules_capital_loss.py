"""The ``capital_loss`` rule: the capital-loss carry-forward ledger (issue #140).

A realized capital LOSS must not evaporate: once the ``superficial_loss`` rule
has allowed it, its includable part joins a pool that lowers the tax on later
gains. It NEVER deducts against ordinary income: the pool's only consumer is the
retirement drawdown's lead tax-free slice, which shelters a capital gain alone.

The pool falls by what that slice used, and by nothing else. A forced sale, the
sale of the borrowed portfolio, a sale that pays home-equity interest, a loan
prepayment and a property sale all pay their full tax today, so they leave the pool alone. Until each of them is given
the pool when it prices its tax, that tax is higher than it should be (#140).

Carryback is deliberately out of scope: this is a forward-only projection.

One module per government program (DP#10). Runs AFTER ``superficial_loss``,
which decides which losses are allowed.
"""

from __future__ import annotations

from rule_registry import RuleContext, YearWorkingState, rule


@rule('capital_loss')
def apply_capital_loss(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #140: close the year's pool of capital losses, one for each adult.

    Reads ``ws.cg_loss_offset_used`` (includable dollars the drawdown sheltered)
    and ``ws.capital_loss_allowed`` (raw dollars of loss allowed this year).
    DP#25: the pool primitive is imported lazily inside the body. DP#20: the
    inclusion rate is the config-supplied year value, never hardcoded. With an
    empty pool and no loss, everything stays 0.0 (DP#32).

    Returns True when the pool was used or leaves the year non-empty.
    """
    from capital_loss_carryforward import settle_year

    inclusion = ctx.config.capital_gains_inclusion
    if not 0.0 <= inclusion <= 1.0:
        raise ValueError(f"capital-gains inclusion rate out of range: {inclusion!r}")
    for owner in sorted({*ws.opening_capital_loss_carryforward, *ws.capital_loss_allowed}):
        added = ws.capital_loss_allowed.get(owner, 0.0) * inclusion
        ws.capital_loss_added[owner] = added
        ws.new_capital_loss_carryforward[owner] = settle_year(
            opening_pool=ws.opening_capital_loss_carryforward.get(owner, 0.0),
            used=ws.cg_loss_offset_used.get(owner, 0.0), added=added)
    return any(ws.new_capital_loss_carryforward.values()) or bool(ws.cg_loss_offset_used)
