"""Quebec's limit on investment expenses at the end of the year, in both of its taxes.

``quebec_retired_interest`` settles what a retired borrower's interest already lowered.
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


def _slice(tax, bottom: float, amount: float) -> float:
    return tax(bottom + amount) - tax(bottom)


def _on_reduced_pension(ws: YearWorkingState, ctx: RuleContext) -> list:
    """``(bottom, amount, interest)`` of each income of a retired first adult that was taxed
    on top of a pension less some loan interest.

    The pension is their own, except for the sale of the borrowed portfolio. That one is
    priced on the couple's pensions, so more interest can lower it."""
    own, couple = ws.interest_taken_off_pension, ws.interest_taken_off_couple
    pension = ws.drawdown_other_taxable_income_primary
    planned = ws.drawdown_taxable_primary
    forced = ws.forced_taxable_by_owner.get('primary', 0.0)
    emergency = ws.emergency_taxable_by_owner.get('primary', 0.0)
    unwound = ctx.config.capital_gains_inclusion * ws.sm_unwind_realized_gain
    before = (pension + planned + forced + ws.heloc_servicing_taxable
              + ws.loan_prepayment_taxable
              + ws.sale_taxable_by_owner.get('primary', 0.0) - emergency)
    return [(pension, planned, own), (pension + planned, forced, own),
            (ws.drawdown_other_taxable_income + ws.drawdown_taxable - unwound, unwound, couple),
            (before, emergency, own)]


def _quebec_brackets_tax(ctx: RuleContext):
    from tax_calculator import tax_on_income

    _, brackets = ctx.config.tax_schedule.split(ctx.calendar_year)
    return lambda income: tax_on_income(max(0.0, income), brackets)


def _interest_worth(saved: float, income: float, interest: float, tax) -> float:
    """How much of ``interest``, deducted from ``income``, saves ``saved`` of tax.

    No rate is chosen and nothing is divided. The deduction goes down from the top of the
    income, through as many brackets as it crosses, as on the return. The answer is between
    0 and ``interest``, and never above the income, because interest beyond it lowers
    nothing. The tax rises with the income, so halving the interval finds it."""
    interest = min(interest, max(0.0, income))
    if tax(income) - tax(income - interest) <= saved:
        return interest
    low, high = 0.0, interest
    for _ in range(60):
        middle = (low + high) / 2
        if tax(income) - tax(income - middle) < saved:
            low = middle
        else:
            high = middle
    return high


def _quebec_income(ws: YearWorkingState, ctx: RuleContext) -> float:
    """The first adult's income of the year on Quebec's return, before the interest on home
    loans.

    ``_income_before_deductions`` is already less all of their private loan interest, and
    Quebec takes off only what it allows. It also leaves out what the taxable account pays,
    which is taxed apart, and the capital losses."""
    from rules_amt import ADULTS, _gains, _income_before_deductions, taxable_gains

    owed, allowed = loan_interest_allowed(ws, ctx, 'primary')
    gains = {role: taxable_gains(ws, ctx, role) for role in ADULTS}
    total = sum(gains.values())
    # The losses of other years that the planned withdrawal used are already off its gain.
    past_losses = (min(ws.capital_loss_offset_applied, total) * gains['primary'] / total
                   if total > 0 else 0.0)
    return (_income_before_deductions(ws, ctx, 'primary') + owed - allowed
            + ws.quebec_account_income
            - _gains(ws, ctx, 'primary').loss_deducted - past_losses)


@rule('quebec_retired_interest')
def apply_quebec_retired_interest(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Stop interest that lowered a retired borrower's Quebec tax from waiting too.

    The planned withdrawal takes the year's loan interest off the pension and the rent on
    the combined brackets, so in Quebec too, above its limit (#329). A dollar of interest
    can lower Quebec's tax only once. So what it lowered above the limit no longer waits,
    and what lowered nothing still does.

    Interest taken off the pension only moves the withdrawals to lower brackets, because the
    pension itself isn't taxed yet (#329). It lowers no tax when there is no withdrawal, or
    when both places are in the same bracket. So this measures the Quebec tax that was really
    saved, then finds how much interest is worth that much at the top of the year's income.

    Two limits. The withdrawal is taken as it was: without the interest it would have been
    larger, to pay its own tax. That difference isn't counted, so too much interest can
    keep waiting, in the household's favour: more than half of it in the worst case found.
    And the tax is counted before credits, as the program charges it on a pension year
    (#325, #329), so on a small rent the interest can lower a tax that the return wouldn't
    charge.
    """
    from rules_leverage import in_quebec

    off_pension, off_rent = ws.interest_taken_off_pension, ws.interest_taken_off_rent
    # The interest above the first pension comes off the rent and off the spouse's pension. It's
    # the same interest, so it counts once.
    taken = max(off_pension + off_rent, ws.interest_taken_off_couple)
    if not in_quebec(ctx) or taken <= 0:
        return False
    tax = _quebec_brackets_tax(ctx)
    rent = ctx.primary_taxable_income
    saved = tax(rent) - tax(rent - off_rent) + sum(
        _slice(tax, bottom + interest, amount) - _slice(tax, bottom, amount)
        for bottom, amount, interest in _on_reduced_pension(ws, ctx))
    if saved <= 0:
        return False
    worth = _interest_worth(saved, _quebec_income(ws, ctx), taken, tax)
    # ``worth`` is at most the year's interest, so what is left after the part that Quebec
    # allowed is at most the home loan interest that waits.
    ws.qc_interest_above_limit = max(0.0, worth - ws.qc_deductible)
    ws.new_qc_carry_forward -= ws.qc_interest_above_limit
    return ws.qc_interest_above_limit > 0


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
    199). What a retired borrower's interest lowered above the limit counts for half, like
    the rest, and doesn't wait.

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
        above_limit = 0.0
        owed, allowed = loan_interest_allowed(ws, ctx, role)
        if role == 'primary':
            owed += ws.sm_interest_deduction
            allowed += ws.qc_deductible
            above_limit = ws.qc_interest_above_limit
        if owed <= 0 and allowed <= 0:
            continue
        # ``sm_interest`` writes it for every adult who owes interest or has some waiting.
        income = ws.qc_minimum_tax_income_by_owner[role] + whole_gains(ws, ctx, role)
        half = (owed - above_limit) / 2
        past_losses = _past_losses(ws, total) * gains[role] / total if total > 0 else 0.0
        waiting = ws.opening_qc_minimum_tax_carry.get(role, 0.0)
        waits = max(0.0, half + past_losses - income)
        used = min(max(0.0, allowed - owed), max(0.0, income - half - past_losses), waiting)
        ws.qc_minimum_tax_expenses[role] = above_limit / 2 + half - waits + used
        ws.new_qc_minimum_tax_carry[role] = waiting + waits - used
        changed = True
    return changed
