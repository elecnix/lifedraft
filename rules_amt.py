"""The ``amt`` rule: the year-end Alternative Minimum Tax assessment.

ITA s.127.5-127.6 (#710/#747/#754), plus Quebec's separate IMR. Runs DEAD LAST
in ``RULE_ORDER`` -- it is an assessment over ALL of the year's realized income,
so it must follow ``solvency``, whose forced liquidations can each realize a
capital gain the AMT base reads.

One module per government program (DP#10). Canada has no joint return, so each
adult is assessed on their own income (issue #610).

Split out of ``simulation_rules.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from rule_registry import RuleContext, YearWorkingState, rule

ADULTS = ('primary', 'spouse')


def _income_before_deductions(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """This adult's income for the whole year, before the capital losses of the year, the
    loan interest and the losses of other years.

    Unlike ``rules_solvency.taxable_income_so_far``, it counts OAS after its repayment,
    and the rent and loan interest that a retired adult still receives.

    The interest on private loans is already off, so it's below 0 for an adult who owes
    more of it than their income (issue #834)."""
    if role == 'primary':
        start = ctx.primary_taxable_income
        # The drawdown takes the interest off its own copy of this pension, so the whole
        # amount is what the spouse's leaves of the couple's.
        pension = (ws.cpp_income + ws.pension_income
                   - ws.drawdown_other_taxable_income_spouse)
        oas = ws.drawdown_oas_gross_primary
        # The pot that servicing the line and prepaying the loan sold is the first adult's.
        planned = (ws.drawdown_taxable_primary + ws.heloc_servicing_taxable
                   + ws.loan_prepayment_taxable)
    else:
        start = ctx.spouse_taxable_income
        pension = ws.drawdown_other_taxable_income_spouse
        oas = ws.drawdown_oas_gross_spouse
        planned = ws.drawdown_taxable_spouse
    # ``sale_taxable_by_owner`` holds the emergency sales too, so ``solvency_taxable`` isn't
    # added.
    return (start - ws.rrsp_deducted_by_owner.get(role, 0.0) + pension
            + oas - ws.oas_taken_back_by_owner.get(role, 0.0) + planned
            + ws.forced_taxable_by_owner.get(role, 0.0)
            + ws.sale_taxable_by_owner.get(role, 0.0))


@dataclass(frozen=True)
class _Gains:
    """One adult's gains, after the losses of the year."""
    investments: float  # the whole gain
    property_half: float  # the taxed half of the gain on their share of a sold property
    loss_deducted: float  # what those losses take off the taxable income


def _gains(ws: YearWorkingState, ctx: RuleContext, role: str) -> _Gains:
    """This adult's gains of the year.

    Each gain goes to the adult whose income already holds its taxed half. The program
    keeps one non-registered account for the couple and counts it as the first adult's
    (issue #602), but the planned withdrawal is taxed to the only retired adult.

    A loss counts in full against the year's gains (TP-776.42, note 2; T691, line 15), and
    never against other income. What is left of it is carried forward (``capital_loss``)."""
    planned = ws.drawdown_realized_capital_gain - ws.sm_unwind_realized_gain
    only_spouse_retired = ctx.spouse_retired and not ctx.primary_retired
    investments = planned if only_spouse_retired == (role == 'spouse') else 0.0
    property_half = ws.property_gain_by_owner.get(role, 0.0)
    on_investments = on_property = 0.0
    if role == 'primary':
        investments += (ws.sm_unwind_realized_gain
                        + ws.solvency_realized_gain - ws.solvency_realized_loss
                        + ws.heloc_servicing_realized_gain
                        + ws.loan_prepayment_realized_gain)
        # ``solvency_realized_loss`` is negative. The part denied under #141 doesn't count.
        loss = max(0.0, -ws.solvency_realized_loss
                   - ws.superficial_loss_position_adjustment)
        on_investments = min(loss, investments)
        on_property = min((loss - on_investments) / 2, property_half)
    return _Gains(
        investments=investments - on_investments,
        property_half=property_half - on_property,
        loss_deducted=ctx.config.capital_gains_inclusion * on_investments + on_property)


def taxable_gains(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """The taxed part of this adult's gains of the year, after the year's losses. The exempt
    part of a home isn't in it."""
    gains = _gains(ws, ctx, role)
    return max(0.0, ctx.config.capital_gains_inclusion * gains.investments
               + gains.property_half)


def whole_gains(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """The same gains before the inclusion rate, as the minimum tax counts them. The exempt
    part of a home isn't in it either."""
    gains = _gains(ws, ctx, role)
    return max(0.0, gains.investments + 2 * gains.property_half)


def quebec_income_and_tax(ws: YearWorkingState, ctx: RuleContext, role: str) -> tuple:
    """``(income, tax)``: this adult's Quebec taxable income of the year with what Quebec
    allowed so far, and the function that gives the tax on an income, after credits."""
    from countries.canada.tax_calc import quebec_tax

    schedule = ctx.config.tax_schedule
    tax_year = schedule.tax_year(ctx.calendar_year)
    before = {r: _income_before_deductions(ws, ctx, r) - _gains(ws, ctx, r).loss_deducted
              for r in ADULTS}
    # The year's interest on private loans is already deducted in full, so what Quebec
    # refused of it comes back.
    income = (before[role] + ws.new_qc_loan_carry_forward.get(role, 0.0)
              - ws.opening_qc_loan_carry_forward.get(role, 0.0))
    if role == 'primary':
        income -= ws.qc_deductible + ws.qc_interest_above_limit
    others, gifts = _quebec_credits(
        ws, ctx, tax_year, role, {r: max(0.0, before[r]) for r in ADULTS})

    def tax(amount: float) -> float:
        return max(0.0, quebec_tax(max(0.0, amount), tax_year, schedule.provider)
                   - others - gifts)
    return max(0.0, income), tax


@dataclass(frozen=True)
class _Assessment:
    """One adult's two minimum taxes. A surcharge is owed this year. The room is how much
    of a credit carried in can come back."""
    income: float
    federal: float
    federal_room: float
    quebec: float
    quebec_room: float


def _quebec_credits(ws: YearWorkingState, ctx: RuleContext, tax_year: int, role: str,
                    income: Dict[str, float]) -> tuple:
    """An adult's Quebec non-refundable credits for the minimum tax: all but gifts, then
    gifts (TP-776.42, Work Chart 7, issue #812). ``income`` gives both adults' incomes:
    the medical threshold is on their sum (issue #821).

    ``quebec_tax`` is the tax on the brackets alone, so the basic credit is taken off
    here, like the federal one. When #325 puts that credit in the regular Quebec tax, it
    must leave this function. The credit for age, living alone and retirement income
    isn't counted yet (#329).
    """
    from rules_credits import quebec_declared_credits

    provider = ctx.config.tax_schedule.provider
    data = provider.get_year_data(tax_year, province='quebec')
    medical, gifts = quebec_declared_credits(
        ctx.config.member_by_role(role, {}), income[role], sum(income.values()),
        ctx.calendar_year, provider)
    return (data.basic_personal_amount * data.qc_non_refundable_credit_rate
            + ws.quebec_tuition_credit_by_owner.get(role, 0.0) + medical), gifts


def _assess(ws: YearWorkingState, ctx: RuleContext, role: str,
            before_deductions: Dict[str, float], gains: _Gains) -> _Assessment:
    """Compare the regular and the minimum taxes of one adult (issue #610)."""
    from countries.canada.amt import (
        AMTParameters,
        QuebecIMRParameters,
        compute_quebec_imr,
        total_tax_with_amt,
    )
    from rules_quebec_limit import loan_interest_allowed
    from countries.canada.tax_calc import (
        compute_non_refundable_credits,
        federal_tax_before_abatement,
        quebec_tax,
    )

    province = ctx.config.province
    # Issue #806: the tables are the household's own, at its inflation rate, and the
    # start year's when it freezes its brackets.
    schedule = ctx.config.tax_schedule
    provider = schedule.provider
    tax_year = schedule.tax_year(ctx.calendar_year)
    # The minimum tax modelled here is a change of law from 2024, which a freeze
    # doesn't undo: a run frozen at 2023 uses 2024's exemption beside 2023's brackets.
    minimum_tax_year = max(tax_year, 2024)

    income = before_deductions[role]
    # The borrowing and the losses it left are the first adult's, as everywhere else.
    # Interest lowers the income, as far as it goes, then the losses of other years
    # (#570). Only what was really deducted comes back in the minimum tax, for half.
    # Quebec allows its own amounts, limited to investment income: one in its regular tax
    # and another in its minimum tax (issue #834). ``income`` is already less the year's
    # interest on private loans.
    interest = quebec_interest = loss = 0.0
    if role == 'primary':
        interest = min(max(0.0, ws.sm_interest_deduction), income)
        quebec_interest = ws.qc_deductible + ws.qc_interest_above_limit
        loss = min(max(0.0, ws.federal_non_capital_loss_deducted), income - interest)
    taxable_income = income - interest - loss
    loan_interest, quebec_loan_interest = loan_interest_allowed(ws, ctx, role)
    # An income below 0 means that a part of this interest lowered nothing.
    unused = max(0.0, gains.loss_deducted - _income_before_deductions(ws, ctx, role))
    loan_interest = max(0.0, loan_interest - unused)

    retired, pay = ((ctx.primary_retired, ctx.primary_income_pre) if role == 'primary'
                    else (ctx.spouse_retired, ctx.spouse_income_pre))
    # BASIC federal tax: after the non-refundable credits, before the Quebec abatement --
    # the figure the minimum amount is measured against (CRA T691, Part 2, line 7,
    # issue #641). Quebec's refundable credits aren't part of it (#745).
    credits = compute_non_refundable_credits(
        0.0 if retired else pay, taxable_income, tax_year, province, provider)['total']
    basic_federal_tax = max(0.0, federal_tax_before_abatement(
        taxable_income, tax_year, province, provider) - credits)
    # A Quebec resident gets the abatement on whichever of the two is higher (T691,
    # Part 6), so only this share of any difference is paid, and only it comes back.
    share_paid = 1.0 - provider.get_year_data(
        tax_year, province=province).provincial_abatement
    inclusion = ctx.config.capital_gains_inclusion
    tax = total_tax_with_amt(
        regular_tax=basic_federal_tax,
        taxable_income=taxable_income,
        # Issue #1082: the declared inclusion rate, as for every sale of investments.
        taxable_capital_gains=inclusion * gains.investments,
        capital_gains_inclusion=inclusion,
        untaxed_property_gain=gains.property_half,
        carrying_charges=interest + loan_interest,
        non_capital_loss_deducted=loss,
        nonrefundable_credits=credits,
        params=AMTParameters.for_year(minimum_tax_year, provider),
    )

    quebec = quebec_room = 0.0
    if province in ('quebec', 'qc'):
        others, gifts = _quebec_credits(ws, ctx, tax_year, role, before_deductions)
        without_interest = taxable_income + interest + loan_interest
        regular = max(0.0, quebec_tax(
            max(0.0, without_interest - quebec_interest - quebec_loan_interest),
            tax_year, provider) - others - gifts)
        imr = compute_quebec_imr(
            regular_qc_tax=regular,
            # The federal figure is after half of the same interest.
            adjusted_income=(tax['adjusted_income'] + 0.5 * (interest + loan_interest)
                             - ws.qc_minimum_tax_expenses.get(role, 0.0)),
            params=QuebecIMRParameters.for_year(minimum_tax_year, provider),
            nonrefundable_credits=others,
            gift_credits=gifts,
        )
        quebec = imr['imr_surcharge']
        quebec_room = max(0.0, regular - imr['imr_minimum'])
    return _Assessment(
        income=taxable_income,
        federal=share_paid * tax['amt_surcharge'],
        federal_room=share_paid * max(0.0, basic_federal_tax - tax['minimum_amount']),
        quebec=quebec, quebec_room=quebec_room)


@rule('amt')
def apply_amt(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Year-end Alternative Minimum Tax assessment (issue #710; ITA s.127.5-127.6).

    AMT ensures a taxpayer with large preference items pays at least a floor
    tax: the household is charged ``max(regular tax, minimum amount)``, and this
    rule books the SURCHARGE (minimum - regular) on top of the regular tax the
    fold already priced. It runs LAST in ``RULE_ORDER`` because AMT is a year-end
    assessment over ALL of the year's realized income -- after the retirement
    drawdown and every forced solvency liquidation have crystallized their gains.

    This is the wiring #710 asked for and #754 unblocked. ``countries.canada.amt``
    -- fully implemented, unit-tested, and called by NOTHING in production -- is
    invoked here on the year's realized income via ``total_tax_with_amt`` ->
    ``compute_amt`` (the ``max(regular, AMT)`` is handled inside). The regular
    federal tax the minimum is measured against is assembled from tax_calc's
    federal helpers (the same federal side as ``compute_total_tax``); the
    provincial tax and Quebec refundable credits play no part in the federal AMT
    comparison, so they are deliberately not pulled in here (their own wiring is
    #745).

    WHY THE REALIZED-CAPITAL-GAIN GATE IS (ALMOST) THE WHOLE STORY (#754). With a
    correct s.127.52(1) base, the ONLY add-back big enough to lift AMTI above
    regular taxable income far enough to clear the basic exemption ABOVE regular
    tax is the 100% capital-gains inclusion (s.127.52(1)(d)): carrying charges
    are only half added back, the RRSP deduction is not an add-back at all, and
    the fold surfaces no stock-option benefit or loss carryover. (Issue #142:
    the year's booked s.20(1)(c) deductions -- ``ws.sm_interest_deduction`` --
    ARE now surfaced as the s.127.52(1)(j)(ii) half-add-back, so a no-gain year
    with a large carrying-charge deduction can also trigger the assessment; the
    gate below includes it. The golden household books 0 every year.) So in a
    year the fold realizes NO capital gain AND books no carrying-charge
    deduction, AMTI equals regular taxable income and the minimum amount can
    never exceed regular tax -- the surcharge is identically 0. The early return
    on ``realized_gain <= 0 and sm_interest_deduction <= 0`` is that arithmetic,
    not a silent "assume no AMT" default (DP#32): it is the exact set of years
    in which AMT provably cannot bite, and it makes the assessment a strict
    no-op for every household the fold surfaces no realized gain or carrying
    charge for (e.g. the #581 golden household, which realizes 0 gains in all 46
    years -> the golden invariant is unmoved by construction).

    MODELLED as of #747 (the three #710 deferrals, all cross-year/parallel):
      * the 50%-of-non-refundable-credits reduction to the minimum amount
        (ITA s.127.531) -- the same federal credits the regular tax is net of
        are passed to ``total_tax_with_amt``;
      * the 7-year AMT carry-forward (ITA s.120.2) -- AMT paid becomes a credit
        recovered against regular tax in a later year where regular tax exceeds
        the minimum amount, expiring after 7 years. The credit balance is
        cross-year state carried in ``ctx.amt_credit_opening`` and written out on
        ``ws.amt_credit_closing`` (pure fold, DP#26);
      * Quebec's separate impôt minimum de remplacement (19%, own exemption;
        TP-776.42) -- a SEPARATE surcharge booked on ``ws.qc_imr_surcharge``,
        with its own carry-forward, when the household is a Quebec resident.

    Reads: ``drawdown_realized_capital_gain`` + ``solvency_realized_gain`` (the
    year's 100%-inclusion realized gain, #754), ``sm_interest_deduction`` (the
    year's booked s.20(1)(c) deductions, half added back -- #142),
    each adult's part of the year's withdrawals and sales, their pension and OAS
    (already on ws), their taxable income so far off ``ctx``, and the opening minimum-tax
    credit balances (``ctx.amt_credit_opening`` / ``ctx.qc_imr_credit_opening``).
    Writes: ``amt_surcharge`` / ``qc_imr_surcharge`` / ``amt_taxable_income``,
    the recovered-credit and closing-balance fields, and charges the NET tax
    (new surcharges minus recovered credits) against the non-registered pot.
    Issue #1082: whatever slice of that net charge the pot cannot fund is
    recorded on ``amt_unfunded`` (surfaced on YearResult alongside the gross
    ``amt_net_charge``) -- reported, never silently absorbed (DP#32).

    Returns True whenever a minimum tax is assessed OR a carried credit is
    recovered, so the #584 coverage sweep sees it fire and stay a no-op for a
    household that neither realizes a gain nor carries a credit (the golden
    household: opening balance empty and 0 realized gain every year, so the
    fast no-op below fires unconditionally and the invariant is unmoved).
    """
    from countries.canada.amt import carry_forward_amt_credit

    gains = {role: _gains(ws, ctx, role) for role in ADULTS}
    # Fast no-op: with no gain, no deduction that the minimum tax adds back and no credit
    # carried in, neither a new charge nor a recovery is possible. The golden household
    # hits this every one of its 46 years.
    if not any(g.investments > 0 or g.property_half > 0 for g in gains.values()) \
            and ws.sm_interest_deduction <= 0 \
            and ctx.primary_private_loan_deduction + ctx.spouse_private_loan_deduction <= 0 \
            and ws.federal_non_capital_loss_deducted <= 0 \
            and not any(ctx.amt_credit_opening.values()) \
            and not any(ctx.qc_imr_credit_opening.values()):
        return False

    # AMT parameters are year-versioned and only defined for a real tax year;
    # a direct unit-test caller that omits calendar_year gets the projection
    # INDEX here (0, 1, ...), which is not a tax year. The live run always
    # supplies the absolute calendar year (start_year + year). A run that starts
    # in 2023 has no minimum tax that year: the regime before 2024 isn't modelled.
    year = ctx.calendar_year
    if year < 2024:
        return False

    income = {role: max(0.0, _income_before_deductions(ws, ctx, role)
                        - gains[role].loss_deducted) for role in ADULTS}
    adults = {role: _assess(ws, ctx, role, income, gains[role]) for role in ADULTS}

    # A credit comes back only against the tax of the adult who paid it, for 7 years
    # (ITA s.120.2). This year's own charge becomes a credit further down, once it is
    # known how much of it was paid (#609).
    def recovered(opening, room: str) -> float:
        return sum(carry_forward_amt_credit(
            opening.get(role, ()), year, 0.0, getattr(adult, room))[0]
            for role, adult in adults.items())

    ws.amt_taxable_income = sum(a.income for a in adults.values())
    ws.amt_surcharge = sum(a.federal for a in adults.values())
    ws.qc_imr_surcharge = sum(a.quebec for a in adults.values())
    ws.amt_credit_recovered = recovered(ctx.amt_credit_opening, 'federal_room')
    ws.qc_imr_credit_recovered = recovered(ctx.qc_imr_credit_opening, 'quebec_room')

    # ── Net cash effect on the non-registered pot ──
    # New minimum-tax surcharges (federal + QC) are charged to the non-reg pot
    # whose disposition triggered them; recovered credits are a genuine tax
    # refund credited BACK to it. Net them so a year that only recovers (a later
    # low-minimum year) restores cash, and a year that only pays draws it.
    new_charge = ws.amt_surcharge + ws.qc_imr_surcharge
    came_back = ws.amt_credit_recovered + ws.qc_imr_credit_recovered
    net_charge = new_charge - came_back
    # Issue #1082: surface the assessed net charge and whatever slice of it the
    # non-reg pot cannot fund. A household realizing a large gain while its
    # non-reg pot is already drained (the #1043 servicing rule empties it
    # first) owes a minimum tax on money it no longer holds -- discarding that
    # remainder understated tax and overstated leveraged net worth. Reported,
    # never absorbed (DP#32), mirroring heloc_interest_unfunded (#681).
    ws.amt_net_charge = max(0.0, net_charge)
    ws.amt_unfunded = 0.0
    if net_charge > 0:
        # ACB is floored to the reduced balance so acb <= fmv holds (paying the
        # tax is a cash draw at book value, not a further taxable disposition).
        funded = min(net_charge, ws.new_nonreg_bal)
        ws.amt_unfunded = net_charge - funded
        ws.new_nonreg_bal -= funded
        if ws.new_nonreg_acb > ws.new_nonreg_bal:
            ws.new_nonreg_acb = ws.new_nonreg_bal
    elif net_charge < 0:
        # Net refund: the recovered credit reduced regular tax below what was
        # charged. Reinvest it in the non-reg pot at book value (bal and acb
        # rise together, so acb <= fmv is preserved).
        refund = -net_charge
        ws.new_nonreg_bal += refund
        ws.new_nonreg_acb += refund

    # ── Credits carried out ──
    # Only tax that was paid comes back later (#609). Credits recovered this
    # year count as payment. One charge covers every adult's taxes, so when it is paid
    # in part, each credit is its surcharge times the share paid.
    paid_share = 1.0 if not ws.amt_unfunded else 1.0 - ws.amt_unfunded / new_charge

    def carried_out(opening, charge: str, room: str) -> Dict[str, tuple]:
        return {role: tuple(carry_forward_amt_credit(
            opening.get(role, ()), year, getattr(adult, charge) * paid_share,
            getattr(adult, room))[1]) for role, adult in adults.items()}

    ws.amt_credit_closing = carried_out(ctx.amt_credit_opening, 'federal', 'federal_room')
    ws.qc_imr_credit_closing = (
        carried_out(ctx.qc_imr_credit_opening, 'quebec', 'quebec_room')
        if ctx.config.province in ('quebec', 'qc') else ctx.qc_imr_credit_opening)

    return new_charge > 0 or came_back > 0
