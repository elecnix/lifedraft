"""Quebec's limit on investment expenses at the end of the year, in both of its taxes.

``quebec_minimum_tax_expenses`` works out what the minimum tax deducts.

Quebec allows a person's investment expenses only up to their investment income of the
year, and that income includes the year's taxable capital gains. ``sm_interest`` applies
this limit in the regular tax without the gains of the year's sales, so interest can keep
waiting in a year when the return would deduct it (#834). That needs one return for the
whole year (#329). The minimum tax counts the gains already:

- Schedule N of the Quebec return, TP-1.D.N-V (2025-12): line 34 adds the taxable gains to
  the investment income, and line 52 counts the capital losses of other years as an
  expense. https://www.revenuquebec.ca/documents/en/formulaires/tp/2025-12/TP-1.D.N-V%282025-12%29.pdf
- The 2025 guide to the return: line 34 takes line 139 of the return (line 260), and what
  waited from other years can use what the year's expenses leave (line 252).

One module per government program (DP#10).
"""

from __future__ import annotations

from rule_registry import RuleContext, YearWorkingState, rule


def _past_losses(ws: YearWorkingState, gains: float) -> float:
    """The capital losses of other years used against the couple's taxable gains."""
    return min(gains, ws.cg_loss_offset_used + ws.capital_loss_offset_applied)


def loan_interest_allowed(ws: YearWorkingState, ctx: RuleContext, role: str) -> tuple:
    """``(owed, allowed)``: this adult's private loan interest of the year, and what the
    regular Quebec tax allows of it and of what waited."""
    owed = (ctx.primary_private_loan_deduction if role == 'primary'
            else ctx.spouse_private_loan_deduction)
    waited = ws.opening_qc_loan_carry_forward.get(role, 0.0)
    return owed, owed + waited - ws.new_qc_loan_carry_forward.get(role, 0.0)


@rule('quebec_minimum_tax_expenses')
def apply_quebec_minimum_tax_expenses(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """What Quebec's minimum tax deducts of each adult's investment expenses.

    Form TP-776.42-V (2026-10), Work Chart 6. The minimum tax counts half of the year's
    expenses, up to the year's investment income (lines 201 to 215). That income holds the
    whole of a gain, not its taxable half: line 205 has the half already, and line 207 adds
    it again. It has no dividend gross-up (line 212), which the program never adds. What
    exceeds that income waits in a balance of its own, apart from the regular tax's (line
    234). In a year when the regular tax uses waiting expenses, the minimum tax deducts as
    much, but only up to the income left and that balance (line 235).

    The capital losses of other years are expenses here too (line 181), counted whole (line
    199).

    The balance is updated every year, whether or not a minimum tax is owed. It is 0 when
    the projection starts, like the regular one, because the household document has no
    place for either.
    """
    from rules_amt import ADULTS, taxable_gains, whole_gains
    from rules_leverage import in_quebec

    ws.new_qc_minimum_tax_carry = dict(ws.opening_qc_minimum_tax_carry)
    if not in_quebec(ctx):
        return False
    changed = False
    gains = {role: taxable_gains(ws, ctx, role) for role in ADULTS}
    total = sum(gains.values())
    for role in ADULTS:
        owed, allowed = loan_interest_allowed(ws, ctx, role)
        if role == 'primary':
            owed += ws.sm_interest_deduction
            allowed += ws.qc_deductible
        if owed <= 0 and allowed <= 0:
            continue
        # ``sm_interest`` writes it for every adult who owes interest or has some waiting.
        income = ws.qc_minimum_tax_income_by_owner[role] + whole_gains(ws, ctx, role)
        half = owed / 2
        past_losses = _past_losses(ws, total) * gains[role] / total if total > 0 else 0.0
        waiting = ws.opening_qc_minimum_tax_carry.get(role, 0.0)
        waits = max(0.0, half + past_losses - income)
        used = min(max(0.0, allowed - owed), max(0.0, income - half - past_losses), waiting)
        ws.qc_minimum_tax_expenses[role] = half - waits + used
        ws.new_qc_minimum_tax_carry[role] = waiting + waits - used
        changed = True
    return changed
