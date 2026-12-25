"""Quebec's limit on investment expenses at the end of the year.

``quebec_retired_interest`` settles what a retired borrower's interest already lowered.

Quebec allows a person's investment expenses only up to their investment income of the
year, and that income includes the year's taxable capital gains (issue #834):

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
    """``(bottom, amount)`` of each income of a retired first adult that was taxed on top of
    the pension left after the loan interest."""
    pension = ws.drawdown_other_taxable_income_primary
    planned = ws.drawdown_taxable_primary
    forced = ws.forced_taxable_by_owner.get('primary', 0.0)
    emergency = ws.emergency_taxable_by_owner.get('primary', 0.0)
    unwound = ctx.config.capital_gains_inclusion * ws.sm_unwind_realized_gain
    before = (pension + planned + forced + ws.heloc_servicing_taxable
              + ws.loan_prepayment_taxable
              + ws.sale_taxable_by_owner.get('primary', 0.0) - emergency)
    return [(pension, planned), (pension + planned, forced),
            (ws.drawdown_other_taxable_income + ws.drawdown_taxable - unwound, unwound),
            (before, emergency)]


def _quebec_brackets_tax(ctx: RuleContext):
    from tax_calculator import tax_on_income

    _, brackets = ctx.config.tax_schedule.split(ctx.calendar_year)
    return lambda income: tax_on_income(max(0.0, income), brackets)


def _interest_worth(saved: float, income: float, interest: float, tax) -> float:
    """How much of ``interest``, deducted from ``income``, saves ``saved`` of tax.

    No rate is chosen and nothing is divided. The deduction goes down from the top of the
    income, through as many brackets as it crosses, as on the return. The answer is between
    0 and ``interest``. The tax rises with the income, so halving the interval finds it."""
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
    a little larger, to pay its own tax, and that difference isn't counted. And the tax is
    counted before credits, as the program charges it on a pension year (#325, #329), so on
    a small rent the interest can lower a tax that the return wouldn't charge.
    """
    from rules_amt import _income_before_deductions
    from rules_leverage import in_quebec

    off_pension, off_rent = ws.interest_taken_off_pension, ws.interest_taken_off_rent
    if not in_quebec(ctx) or off_pension + off_rent <= 0:
        return False
    tax = _quebec_brackets_tax(ctx)
    rent = ctx.primary_taxable_income
    saved = tax(rent) - tax(rent - off_rent) + sum(
        _slice(tax, bottom + off_pension, amount) - _slice(tax, bottom, amount)
        for bottom, amount in _on_reduced_pension(ws, ctx))
    if saved <= 0:
        return False
    worth = _interest_worth(saved, _income_before_deductions(ws, ctx, 'primary'),
                            off_pension + off_rent, tax)
    home_loans = ws.new_qc_carry_forward - ws.new_qc_loan_carry_forward.get('primary', 0.0)
    ws.qc_interest_above_limit = min(home_loans, max(0.0, worth - ws.qc_deductible))
    ws.new_qc_carry_forward -= ws.qc_interest_above_limit
    return ws.qc_interest_above_limit > 0
