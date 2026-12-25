"""Quebec's limit on investment expenses at the end of the year, in both of its taxes.

``quebec_retired_interest`` settles what a retired borrower's interest already lowered.
``quebec_gains_limit`` lets a sale's gain release waiting interest in the regular tax.
``quebec_minimum_tax_expenses`` works out what the minimum tax deducts.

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


def _quebec_tax_charged(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """Quebec's part of the tax that the year has charged this adult so far.

    Each income was taxed where it arose, on top of what was known then, so the parts don't
    add up to the tax on the whole income. This follows each of them: the year's pay and
    rent, Quebec's limit on private loans, RRSP and loan interest, property sales,
    withdrawals and emergency sales. The pension's own tax isn't charged yet (#329)."""
    from rules_contributions import _deduction_base

    tax = _quebec_brackets_tax(ctx)
    emergency = ws.emergency_taxable_by_owner.get(role, 0.0)
    unwound = (ctx.config.capital_gains_inclusion * ws.sm_unwind_realized_gain
               if role == 'primary' else 0.0)
    property_sales = ws.sale_taxable_by_owner.get(role, 0.0) - emergency - unwound
    rrsp = ws.rrsp_deducted_by_owner.get(role, 0.0)
    rrsp_saving = 0.0
    if rrsp:
        # Its base counts the pension, which was still whole at that time.
        base = _deduction_base(ws, ctx, role) + (
            ws.interest_taken_off_pension if role == 'primary' else 0.0)
        rrsp_saving = tax(base) - tax(base - rrsp)
    if role == 'primary':
        start, retired = ctx.primary_taxable_income, ctx.primary_retired
        total = ws.qc_expense_limit_tax_primary
        owed, allowed = loan_interest_allowed(ws, ctx, role)
        whole = start + owed - allowed
        both = (start + ctx.spouse_taxable_income + ws.drawdown_other_taxable_income
                + ws.interest_taken_off_pension)
        total += (_slice(tax, both, ws.heloc_servicing_taxable)
                  + _slice(tax, start, ws.loan_prepayment_taxable))
        if retired:
            total -= tax(start) - tax(start - ws.interest_taken_off_rent)
            return (total + tax(start) - rrsp_saving
                    + _slice(tax, start, property_sales)
                    + sum(_slice(tax, *part) for part in _on_reduced_pension(ws, ctx)))
        total -= tax(whole) - tax(whole - ws.qc_deductible)
        interest = ws.sm_interest_deduction
        planned = (ws.drawdown_taxable_primary + ws.heloc_servicing_taxable
                   + ws.loan_prepayment_taxable)
        pension = 0.0
    else:
        start, retired = ctx.spouse_taxable_income, ctx.spouse_retired
        total, interest = ws.qc_expense_limit_tax_spouse, 0.0
        planned = ws.drawdown_taxable_spouse
        pension = ws.drawdown_other_taxable_income_spouse
    forced = ws.forced_taxable_by_owner.get(role, 0.0)
    base = pension if retired else max(0.0, start - rrsp - interest)
    return (total + tax(start) - rrsp_saving
            + _slice(tax, start, property_sales)
            + _slice(tax, pension, ws.drawdown_taxable_spouse if role == 'spouse' else 0.0)
            + _slice(tax, base + planned, forced)
            + _slice(tax, base + planned + forced + property_sales + unwound, emergency))


@rule('quebec_gains_limit')
def apply_quebec_gains_limit(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Deduct the interest that waits, up to the year's taxable gains, for each adult.

    ``sm_interest`` applies the limit first, on the income of the accounts. It can't count
    the gains, because it runs before the sales: the planned withdrawal and the yearly cash
    check both need its result to know how much to sell. So this rule runs once every sale
    is known and the year's losses are settled, and before ``amt``, which reads what
    Quebec allowed.

    When something waits, the investment income that ``sm_interest`` knew is used up, so the
    gains are all that is left. A retired adult without a loan is the exception: nothing
    looks at their dividends, so what waits can be released later than the law allows (#329).

    The capital losses of other years come first. They are the couple's in this program, so
    they are shared like the gains.

    A sale is taxed on its own, often on an income that already has all of the private loan
    interest taken off. So the tax that the released interest saves is never more than what
    the year charged above the tax on the final income: nothing is refunded that wasn't
    charged.

    The tax saved goes to the taxable account at the end of the year, as a recovered
    minimum tax does. It can't lower the sale that caused it.
    """
    from rules_amt import ADULTS, quebec_income_and_tax, taxable_gains
    from rules_leverage import in_quebec

    if not in_quebec(ctx):
        return False
    waiting = {'primary': ws.new_qc_carry_forward,
               'spouse': ws.new_qc_loan_carry_forward.get('spouse', 0.0)}
    gains = {role: taxable_gains(ws, ctx, role) for role in ADULTS}
    total = sum(gains.values())
    if total <= 0 or not any(waiting.values()):
        return False
    left = 1.0 - _past_losses(ws, total) / total

    released = {role: min(waiting[role], gains[role] * left) for role in ADULTS}
    saved = 0.0
    for role in ADULTS:
        if released[role] > 0:
            income, tax = quebec_income_and_tax(ws, ctx, role)
            before_credits = _quebec_brackets_tax(ctx)
            excess = (_quebec_tax_charged(ws, ctx, role)
                      - before_credits(income - released[role]))
            saved += max(0.0, min(tax(income) - tax(income - released[role]), excess))

    from_loans = 0.0
    if released['primary'] > 0:
        from_loans = (released['primary'] / waiting['primary']
                      * ws.new_qc_loan_carry_forward.get('primary', 0.0))
        if from_loans:
            ws.new_qc_loan_carry_forward['primary'] -= from_loans
        ws.new_qc_carry_forward -= released['primary']
        ws.qc_deductible += released['primary'] - from_loans
    if released['spouse'] > 0:
        ws.new_qc_loan_carry_forward['spouse'] -= released['spouse']

    ws.qc_gains_limit_tax_saved = saved
    ws.new_nonreg_bal += saved
    ws.new_nonreg_acb += saved
    return released['primary'] > 0 or released['spouse'] > 0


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
