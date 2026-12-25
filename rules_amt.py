"""The ``amt`` rule: the year-end Alternative Minimum Tax assessment.

ITA s.127.5-127.6 (#710/#747/#754), plus Quebec's separate IMR. Runs DEAD LAST
in ``RULE_ORDER`` -- it is an assessment over ALL of the year's realized income,
so it must follow ``solvency``, whose forced liquidations can each realize a
capital gain the AMT base reads.

One module per government program (DP#10).

Split out of ``simulation_rules.py``.
"""

from __future__ import annotations

from rule_registry import RuleContext, YearWorkingState, rule


def _quebec_credits(ws: YearWorkingState, ctx: RuleContext, tax_year: int) -> tuple:
    """The household's Quebec non-refundable credits for its minimum tax: all but
    gifts, then gifts (TP-776.42, Work Chart 7, issue #812).

    ``quebec_tax`` is the tax on the brackets alone, so the basic credit is taken off
    here, once, like the federal one: the rule adds the adults' incomes together. When
    #325 puts that credit in the regular Quebec tax, it must leave this function.
    The credit for age, living alone and retirement income isn't counted yet (#329).
    """
    from rules_credits import quebec_declared_credits

    config = ctx.config
    provider = config.tax_schedule.provider
    data = provider.get_year_data(tax_year, province='quebec')
    others = (data.basic_personal_amount * data.qc_non_refundable_credit_rate
              + ws.quebec_tuition_credit_applied)
    gifts = 0.0
    family_income = ctx.primary_taxable_income + ctx.spouse_taxable_income
    for role, income in (('primary', ctx.primary_taxable_income),
                         ('spouse', ctx.spouse_taxable_income)):
        medical, given = quebec_declared_credits(
            config.member_by_role(role, {}), income, family_income, ctx.calendar_year,
            provider)
        others += medical
        gifts += given
    return others, gifts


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
    ``drawdown_taxable`` / ``heloc_servicing_taxable`` /
    ``loan_prepayment_taxable`` / ``solvency_taxable`` /
    ``lif_withdrawal`` / government retirement income (already on ws), this
    year's grown employment income off ``ctx``, and the opening minimum-tax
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
    realized_gain = (ws.drawdown_realized_capital_gain
                    + ws.solvency_realized_gain
                    + ws.heloc_servicing_realized_gain
                    + ws.loan_prepayment_realized_gain)
    # Issue #823: the taxed half of a sold property's gain, without the exempt part of a
    # home. The sale taxes half whatever inclusion rate is declared (#809).
    property_gain = sum(ws.property_gain_by_owner.values())
    # Fast no-op: with no realized gain AND no minimum-tax credit carried in,
    # neither a new minimum-tax assessment nor a recovery is possible (a year
    # with no gain has AMTI == regular taxable income, so the minimum cannot
    # exceed regular tax; with no opening credit there is nothing to recover).
    # The golden household hits this every one of its 46 years (DP#32).
    if realized_gain <= 0 and property_gain <= 0 and ws.sm_interest_deduction <= 0 \
            and ws.federal_non_capital_loss_deducted <= 0 \
            and not ctx.amt_credit_opening and not ctx.qc_imr_credit_opening:
        return False

    # AMT parameters are year-versioned and only defined for a real tax year;
    # a direct unit-test caller that omits calendar_year gets the projection
    # INDEX here (0, 1, ...), which is not a tax year. The live run always
    # supplies the absolute calendar year (start_year + year). A run that starts
    # in 2023 has no minimum tax that year: the regime before 2024 isn't modelled.
    if ctx.calendar_year < 2024:
        return False

    from countries.canada.amt import (
        AMTParameters,
        QuebecIMRParameters,
        carry_forward_amt_credit,
        compute_quebec_imr,
        total_tax_with_amt,
    )
    from countries.canada.tax_calc import (
        compute_non_refundable_credits,
        federal_tax_before_abatement,
        quebec_tax,
    )

    province = ctx.config.province
    # Issue #806: the tables are the household's own, at its inflation rate, and the
    # start year's when it freezes its brackets. The carry-forward below still counts
    # calendar years.
    year = ctx.calendar_year
    schedule = ctx.config.tax_schedule
    provider = schedule.provider
    tax_year = schedule.tax_year(year)
    # The minimum tax modelled here is a change of law from 2024, which a freeze
    # doesn't undo: a run frozen at 2023 uses 2024's exemption beside 2023's brackets.
    minimum_tax_year = max(tax_year, 2024)

    # This year's ordinary taxable income: actual employment income (grown, and
    # pre-net of deductions -- a conservative overstatement that RAISES regular
    # tax and so can only SHRINK the surcharge, never fabricate one) plus every
    # taxable retirement component. A RETIRED member earns no salary this year,
    # so their (still-populated) pre-retirement grown income is excluded -- else
    # a retiree realizing a large gain would have regular tax computed as if the
    # salary were still coming in, wrongly suppressing the very AMT the gain owes.
    # The taxable (50%-included) slice of the drawdown's realized gain already
    # lives inside drawdown_taxable (#754), so it is NOT re-added. The HELOC
    # servicing sale, the loan prepayment sale (#513) and the emergency sales (#556)
    # publish theirs apart.
    employment_income = 0.0
    if not ctx.primary_retired:
        employment_income += ctx.primary_income_pre
    if not ctx.spouse_retired:
        employment_income += ctx.spouse_income_pre
    taxable_income = (
        employment_income
        + ws.drawdown_taxable
        + ws.heloc_servicing_taxable
        + ws.loan_prepayment_taxable
        + ws.solvency_taxable
        + property_gain
        + ws.lif_withdrawal
        + ws.cpp_income
        + ws.oas_income
        + ws.pension_income
    )
    # The regular-inclusion slice of the realized gain -- already in
    # taxable_income -- that total_tax_with_amt grosses up to the AMT's 100%
    # inclusion (s.127.52(1)(d)). Issue #1082: the inclusion rate is the
    # household's declared assumption (ctx.config.capital_gains_inclusion),
    # the same one every other disposition in the fold prices with -- not a
    # hardcoded 0.5 that diverges silently if the input declares otherwise.
    inclusion = ctx.config.capital_gains_inclusion
    taxable_capital_gains = inclusion * realized_gain

    # Issue #610: the loan interest lowers the income, as far as the income goes. Only
    # what was really deducted comes back in the minimum tax, for half. Quebec allows
    # its own amount, limited to investment income.
    interest = min(max(0.0, ws.sm_interest_deduction), taxable_income)
    quebec_interest = min(max(0.0, ws.qc_deductible), taxable_income)
    taxable_income -= interest

    # Issue #570: an s.111(1)(a) non-capital-loss carryover is a DEDUCTION from
    # regular taxable income, not merely a preference-item add-back. Remove only
    # the loss dollars the income can actually absorb, then hand that SAME
    # clamped amount to the AMT helper, which adds back the statutory half
    # (s.127.52(1)(i)). Leaving the full loss in the AMT argument would add back
    # half of dollars that never reduced income.
    _pre_loss_taxable_income = taxable_income
    _loss_deducted = min(
        max(0.0, ws.federal_non_capital_loss_deducted),
        _pre_loss_taxable_income)
    taxable_income = _pre_loss_taxable_income - _loss_deducted

    # BASIC federal tax: after the non-refundable credits, before the Quebec
    # abatement -- the figure the minimum amount is measured against (CRA T691,
    # Part 2, line 7, issue #641).
    # The comparison is federal-only, so the provincial tax and Quebec refundable credits
    # (solidarity/QPIP/FSS -- their own deliberate non-wiring, #745) are not part
    # of it and are not computed here.
    gross_fed = federal_tax_before_abatement(taxable_income, tax_year, province, provider)
    nr_credits = compute_non_refundable_credits(
        employment_income, taxable_income, tax_year, province, provider,
    )['total']
    basic_federal_tax = max(0.0, gross_fed - nr_credits)
    # A Quebec resident gets the abatement on whichever of the two is higher (T691,
    # Part 6), so only this share of any difference is paid, and only it comes back.
    share_paid = 1.0 - provider.get_year_data(
        tax_year, province=province).provincial_abatement

    # Pass the same federal non-refundable credits the regular tax is net of:
    # 50% of them reduce the minimum amount (ITA s.127.531, #747), so both sides
    # of the max(regular, minimum) comparison carry the credits.
    tax = total_tax_with_amt(
        regular_tax=basic_federal_tax,
        taxable_income=taxable_income,
        taxable_capital_gains=taxable_capital_gains,
        capital_gains_inclusion=inclusion,
        untaxed_property_gain=property_gain,
        # Issue #142: half of the interest and management fees deducted this year
        # returns to the minimum tax base (s.127.52(1)(j)(ii)).
        carrying_charges=interest,
        # Issue #570: s.111(1)(a) non-capital-loss carryovers deducted this
        # year are only HALF added back to the AMT base (s.127.52(1)(i)).
        # Omitting them would compute a minimum tax as if the prior-year loss
        # had never been deducted. 0.0 for a household with no such loss.
        non_capital_loss_deducted=_loss_deducted,
        nonrefundable_credits=nr_credits,
        params=AMTParameters.for_year(minimum_tax_year, provider),
    )
    surcharge = share_paid * tax['amt_surcharge']
    ws.amt_taxable_income = taxable_income
    ws.amt_surcharge = surcharge

    # ── Federal 7-year carry-forward (ITA s.120.2, #747) ──
    # Recover a carried credit in a year regular tax exceeds the minimum amount,
    # up to that excess. This year's own surcharge is booked as a credit
    # further down, once it is known how much of it was paid (#609).
    fed_room = share_paid * max(0.0, basic_federal_tax - tax['minimum_amount'])
    fed_recovered, _ = carry_forward_amt_credit(
        ctx.amt_credit_opening, year, 0.0, fed_room,
    )
    ws.amt_credit_recovered = fed_recovered

    # ── Quebec impôt minimum de remplacement (TP-776.42, #747) ──
    # A separate provincial minimum tax (19%, own exemption), measured against
    # regular Quebec provincial tax, with its own 7-year carry-forward. Booked
    # on ws.qc_imr_surcharge, kept apart from the federal amt_surcharge because
    # they are two distinct taxes. The Quebec non-refundable credits come off the
    # regular tax in full and off the minimum in part (issue #812).
    qc_surcharge = 0.0
    qc_recovered = 0.0
    qc_room = 0.0
    if province in ('quebec', 'qc'):
        credits, gifts = _quebec_credits(ws, ctx, tax_year)
        more_income = interest - quebec_interest
        regular_qc = max(0.0, quebec_tax(taxable_income + more_income, tax_year, provider)
                         - credits - gifts)
        imr = compute_quebec_imr(
            regular_qc_tax=regular_qc,
            adjusted_income=tax['adjusted_income'] + 0.5 * more_income,
            params=QuebecIMRParameters.for_year(minimum_tax_year, provider),
            nonrefundable_credits=credits,
            gift_credits=gifts,
        )
        qc_surcharge = imr['imr_surcharge']
        qc_room = max(0.0, regular_qc - imr['imr_minimum'])
        qc_recovered, _ = carry_forward_amt_credit(
            ctx.qc_imr_credit_opening, year, 0.0, qc_room,
        )
    ws.qc_imr_surcharge = qc_surcharge
    ws.qc_imr_credit_recovered = qc_recovered

    # ── Net cash effect on the non-registered pot ──
    # New minimum-tax surcharges (federal + QC) are charged to the non-reg pot
    # whose disposition triggered them; recovered credits are a genuine tax
    # refund credited BACK to it. Net them so a year that only recovers (a later
    # low-minimum year) restores cash, and a year that only pays draws it.
    new_charge = surcharge + qc_surcharge
    recovered = fed_recovered + qc_recovered
    net_charge = new_charge - recovered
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
    # year count as payment. One charge covers both taxes, so when it is paid
    # in part, each tax's credit is its surcharge times the share paid.
    paid_share = 1.0 if not ws.amt_unfunded else 1.0 - ws.amt_unfunded / new_charge
    ws.amt_credit_closing = tuple(carry_forward_amt_credit(
        ctx.amt_credit_opening, year, surcharge * paid_share, fed_room,
    )[1])
    ws.qc_imr_credit_closing = (
        tuple(carry_forward_amt_credit(
            ctx.qc_imr_credit_opening, year, qc_surcharge * paid_share, qc_room,
        )[1])
        if province in ('quebec', 'qc') else tuple(ctx.qc_imr_credit_opening))

    return surcharge > 0 or qc_surcharge > 0 or recovered > 0
