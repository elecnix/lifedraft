"""Decumulation rules: the discretionary draw, and the one the statute forces.

``retirement_drawdown`` sizes and sources the NET spending target across the
declared drawdown order, re-bracketing per spouse and pricing the OAS clawback;
``rrif_minimum`` charges the mandatory RRIF minimum at 71 (#574) through the
SAME re-bracketing machinery (#825) and nets its after-tax proceeds into the
discretionary sizing (#1001).

Both price against POST-growth balances, so both run after every growth rule;
their relative order (drawdown, then forced minimum) is unchanged.

Split out of ``simulation_rules.py``; the rule bodies are unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, FrozenSet

from decumulation import SPENDING_GAP_ROUNDING
from rule_registry import RuleContext, YearWorkingState, rule
from rules_retirement_income import (
    forced_minimum_tax, pension_income, record_sale_loss, record_withdrawal_tax,
    tax_of_the_year)

if TYPE_CHECKING:
    from countries.canada.withdrawal_tax import Income


@rule('retirement_drawdown')
def apply_retirement_drawdown(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Draw from registered/non-reg accounts (per ``drawdown_order``) to
    cover the NET spending need not met by CPP/OAS/pension
    (issues #294/#363/#579). Depends on every growth/contribution rule
    above -- it prices against POST-growth balances.
    """
    # Issue #1033: route the s.20(1)(c) investment-interest deduction THROUGH
    # the OAS-clawback base and the draw's progressive base. Placed BEFORE the
    # ``drawdown_net_target <= 0`` early return below (Blocker 2: a retiree
    # whose spending is covered without a discretionary draw still has the
    # forced RRIF minimum booking recovery tax in ``apply_rrif_minimum``, which
    # reads ``drawdown_other_taxable_income_primary`` -- so the base reduction
    # must fire even when no discretionary draw is taken). Gated on
    # ``ctx.primary_retired`` (the deduction is the PRIMARY's; Canada has no
    # joint filing) so the primary's deduction never subtracts from the
    # spouse's base in a mixed-phase year (primary working, spouse retired).
    #
    # Major 3: ``sm_interest_deduction`` is the FEDERAL ``total_deductible``
    # (uncapped), not the Quebec-capped ``qc_deductible`` -- the OAS recovery
    # tax is federal and the federal s.20(1)(c) deduction has no investment-
    # income limit. Major 4: the base is FLOORED at 0 -- a deduction larger
    # than the base is a non-capital loss / carry-forward (not modeled here,
    # follow-up), not a silently-forfeited negative base charged at the bottom
    # bracket. Moderate 5: the bracket-fill ceiling sits on the OAS-inclusive
    # base (other_taxable + oas), so it is recomputed consistently from the
    # reduced base + oas (and the ceiling re-derived via ``bracket_ceiling``),
    # so an ``rrsp_bracket_fill`` household prices its draw on the lowered base
    # AND computes headroom on the lowered base -- no D-inconsistency.
    #
    # Exactly one mechanism fires per phase: in retirement the side-credit in
    # ``apply_sm_interest`` is zeroed (its gate), so the routing is the sole
    # capture (clawback relief + draw re-bracketing, both on the balance sheet
    # via ``ws.oas_income`` / retained assets); in accumulation the routing is
    # a no-op (primary not retired -> gate off) and the side-credit handles it.
    # Issue #1083 (the #1033 over-correction): the routing now reaches the
    # PRIMARY's OTHER retirement taxable income too. #1033's known limit (c) --
    # the deduction never offset the rental/loan slice the prologue's
    # ``_income_tax_by_adult`` taxes (employment is zeroed at retirement;
    # rental operating + private-loan interest income survive it), and where
    # the base floored at 0 the whole deduction was stranded -- is fixed here:
    # the share of the deduction the cpp+pension base cannot absorb (the
    # remainder after the floor) is routed against ``ctx.primary_taxable_
    # income`` and its statutory saving booked via
    # ``ws.sm_interest_nondrawdown_tax_saving`` -> ``apply_solvency`` (the
    # tuition_credit precedent: real cash, not an objective side-credit -- the
    # flat side-credit stays gated OFF in retirement, so #1033's double-count
    # does not return). The split is disjoint by construction (absorbed +
    # remainder == D), so no dollar of the deduction is captured twice.
    # Known limits, NOT fixed here: (a) the PRELIMINARY OAS clawback
    # ``member_retirement_income`` books in ``retirement_income`` (BEFORE
    # ``sm_interest`` in RULE_ORDER) on the un-reduced CPP+pension base, so it
    # does not see this deduction; (b) ``drawdown_net_target`` was sized in
    # ``retirement_income`` against the un-reduced base, so the deduction's
    # cash benefit (lower tax -> smaller shortfall) is not fed back into the
    # shortfall; (c) the QC-CAPPED slice (``qc_deductible``) and its
    # carry-forward are still worth $0 once the primary retires -- the
    # provincial cap's release is #1035, out of scope here; (d) the leveraged
    # portfolio's DISTRIBUTED income still never ENTERS the base (the deferred
    # income-flowing half).
    if ctx.primary_retired and (
            ws.sm_interest_deduction + ws.federal_non_capital_loss_deducted
            > 0.0):
        # Issue #570: the CURRENT charge and an opening federal loss are two
        # different tax species. The current charge may reduce the
        # cpp+pension base, which `plan_drawdown_net` prices on COMBINED
        # brackets. A federal-only s.111(1) loss may not: it is routed only
        # against the prologue-taxed rental/loan slice, where it can be valued
        # on the federal split. Reducing the combined draw base with it would
        # shelter provincial tax too.
        from tax_calculator import bracket_ceiling
        _current = ws.sm_interest_deduction
        _prior_loss = ws.federal_non_capital_loss_deducted
        _base_primary_pre = ws.drawdown_other_taxable_income_primary
        _current_in_base = min(_current, _base_primary_pre)
        _current_remainder = _current - _current_in_base
        _prior_remainder = _prior_loss
        ws.interest_in_pension_base = _current_in_base
        ws.drawdown_other_taxable_income = max(
            0.0, ws.drawdown_other_taxable_income - _current)
        ws.drawdown_other_taxable_income_primary = max(
            0.0, ws.drawdown_other_taxable_income_primary - _current)
        # Recompute the OAS-inclusive bracket-fill base consistently from the
        # reduced base (the headroom is bracket_target - bracket_fill_base, so a
        # lower base grows the room before the ceiling -- the deduction frees
        # bracket-fill room, correctly). The base is a float (never None) where
        # the routing fires (retirement_income, which runs first, sets it).
        ws.drawdown_bracket_fill_base = (
            ws.drawdown_other_taxable_income + ws.drawdown_oas_gross)
        ws.drawdown_bracket_fill_base_primary = (
            ws.drawdown_other_taxable_income_primary
            + ws.drawdown_oas_gross_primary)
        # NEW-1: re-derive the ceiling ONLY when it was auto-derived. An
        # EXPLICIT retirement.bracket_fill_target (DP#13) is a fixed dollar
        # ceiling the household declared -- overwriting it with a re-derived
        # bracket_ceiling silently discards the election (the reviewer captured
        # a declared $40,000 overridden to $54,345, a 3.8x over-draw). The base
        # still drops (headroom = explicit - reduced_base grows by D), which is
        # the deduction's correct effect on a fixed ceiling.
        if ctx.year_brackets is not None and not ws.drawdown_bracket_target_explicit:
            ws.drawdown_bracket_target = bracket_ceiling(
                ws.drawdown_bracket_fill_base, ctx.year_brackets)
            ws.drawdown_bracket_target_primary = bracket_ceiling(
                ws.drawdown_bracket_fill_base_primary, ctx.year_brackets)
        # Issue #1083: route the REMAINDER against the primary's prologue-taxed
        # slice. ``ctx.primary_taxable_income`` is exactly the base the
        # prologue's ``_income_tax_by_adult`` taxed (employment zeroed at
        # retirement; rental operating + private-loan interest income survive),
        # and its tax already sits inside ``ctx.after_tax_income`` -- so the
        # statutory saving is booked as cash by ``apply_solvency``, the same
        # path the tuition_credit rule's reduction takes (one booking spelling,
        # DP#9). Valued at bracket-fill via ``deduction_value`` -- the SAME
        # ``tax_on_income`` / year-brackets path that taxed the slice, so a
        # deduction crossing a bracket boundary is worth its actual marginal
        # dollars, never a flat top rate (the pre-#1033 mechanism that is NOT
        # returning here: the objective's side-credit fields stay gated off).
        # Disjoint by construction: the current charge is split into the
        # combined draw base and the prologue slice, while the federal loss is
        # valued only on the prologue share left after the current remainder.
        # A remainder beyond this slice becomes a federal non-capital loss in
        # the ``sm_interest`` rule's dated ledger (issue #570), carried to a
        # later year instead of being silently forfeited.
        if _current_remainder > 0.0 and ctx.primary_taxable_income > 0.0:
            from tax_calculator import deduction_value
            if ctx.year_brackets is not None:
                ws.sm_interest_nondrawdown_tax_saving = deduction_value(
                    ctx.primary_taxable_income, _current_remainder,
                    ctx.year_brackets)
            else:
                # Direct unit-test callers without brackets keep the flat-rate
                # valuation, byte-for-byte the side-credit's own fallback
                # pattern in ``apply_sm_interest`` (the live fold always
                # passes ``year_brackets``).
                ws.sm_interest_nondrawdown_tax_saving = (
                    _current_remainder * ctx.primary_marginal_rate)
        # Issue #570: the opening loss is FEDERAL-only. Value its prologue-slice
        # share on the federal brackets, after the current charge has taken its
        # own share of that income. A federal loss valued on the combined list
        # would invent a provincial credit (DP#32).
        if _prior_remainder > 0.0 and ctx.primary_taxable_income > 0.0:
            _current_slice = min(_current_remainder,
                                 ctx.primary_taxable_income)
            _prior_slice_income = max(
                0.0, ctx.primary_taxable_income - _current_slice)
            if _prior_slice_income > 0.0:
                from rules_leverage import _year_split_brackets_for
                from tax_calculator import deduction_value
                federal, _ = _year_split_brackets_for(ctx)
                if federal is None:
                    raise ValueError(
                        "No federal split tax brackets for this year; "
                        "refusing to value a federal non-capital loss at "
                        "combined federal+provincial rates (DP#32)")
                ws.federal_non_capital_loss_nondrawdown_tax_saving = (
                    deduction_value(_prior_slice_income, _prior_remainder,
                                    federal))
    _price_the_minimum_above_earlier_sales(ws, ctx)
    if ws.drawdown_net_target <= 0:
        return False

    from countries.canada.retirement_transition import _KEY_OWNER, plan_drawdown_net

    draw_canada = {
        'tfsa_primary_balance': ws.new_tfsa_p_bal,
        'tfsa_spouse_balance': ws.new_tfsa_sp_bal,
        'rrsp_balance': ws.new_rrsp_bal,
        'spousal_rrsp_balance': ws.new_spousal_rrsp_bal,
        'spouse_rrsp_balance': ws.new_spouse_rrsp_bal,
        'lif_balance': ws.new_lif_balance,
        'lira_balance': ws.new_lira_balance,
        'fhsa_balance': ws.new_fhsa_bal,
    }
    order = ws.drawdown_order or ['tfsa', 'non_reg', 'rrsp']
    # Issue #1009: liquidate-to-target residual sweep. When the household opts
    # into the die-with-(near)-zero mode, append every drawable FINANCIAL token
    # the configured ``order`` did not already name, so the drawdown liquidates
    # ALL drawable savings (across the accounts the two-slot WorkingState
    # prices: both spouses' TFSA/RRSP, the household non-reg, the slot-0
    # FHSA/LIF) to meet the net target before a shortfall is reported -- rather
    # than delivering $0 while a LIF/FHSA the configured order never named sits
    # and compounds. The configured priority is preserved (the tail runs AFTER
    # the user's tokens); only MISSING tokens are appended.
    #
    # 'lira' is deliberately EXCLUDED from the tail: a LIRA is statutorily
    # locked until it converts to a LIF (age 71 / elected earlier), so drawing
    # it pre-conversion would be a statutory over-draw. Post-conversion its
    # balance is 0 anyway, and the LIF (the decumulation vehicle) IS in the tail.
    # If the configured order uses the capped 'rrsp_bracket_fill' token, the
    # uncapped 'rrsp' token is appended after it -- the bracket-fill priority
    # is preserved (the RRSP fills the chosen bracket first), and liquidate-
    # to-target then draws the RRSP remainder, which is exactly what the
    # die-with-zero mode asked for (the two tokens map to the same balance
    # keys, and the second draw sees the balance already reduced by the first,
    # so there is no double-count).
    # The principal residence is NOT a drawable financial account and is absent
    # from the tail by construction (it is not a _DRAWDOWN_SOURCES token); the
    # spouse's slot-1 LIRA/LIF are not yet read into this two-slot WorkingState,
    # and a second owner's FHSA is not yet drawn (#596).
    #
    # LIF statutory MAXIMUM (#1002): the residual tail appends 'lif' to the
    # order, so #1002's ``lif_discretionary_ceiling`` block below -- which caps
    # the 'lif' token at ``max(0, ws.lif_maximum_withdrawal - ws.lif_withdrawal)``
    # whenever 'lif' is in the order -- AUTOMATICALLY caps the residual LIF draw
    # too. There is ONE LIF-ceiling mechanism (#1002's), reused by the residual
    # sweep by construction; no second spelling (DP#9), no double-cap. Quebec
    # 55+ has no maximum (lif_maximum_withdrawal returns the full balance), so
    # the residual sweep can liquidate the whole LIF; federal respects the
    # factor ceiling and the LIF drains over years instead of in one.
    if ws.liquidate_to_target:
        _RESIDUAL_TAIL = ('tfsa', 'non_reg', 'rrsp', 'fhsa', 'lif')
        _configured = set(order)
        _tail = [t for t in _RESIDUAL_TAIL if t not in _configured]
        if _tail:
            order = list(order) + _tail
    # Issue #363 PR 4: when both spouses are retired, split the taxable draw
    # across their two SEPARATE bracket sets (each spouse's RRSP/RRIF priced
    # against — and clawing back OAS from — that spouse's own income). The net
    # target stays the single pooled `drawdown_net_target` (money conservation
    # unchanged). In a one-retiree year every account is taxed to the retiree.
    if ws.drawdown_two_member_split:
        fill = {'primary': (ws.drawdown_bracket_target_primary,
                            ws.drawdown_bracket_fill_base_primary),
                'spouse': (ws.drawdown_bracket_target_spouse,
                           ws.drawdown_bracket_fill_base_spouse)}
    else:
        retiree = 'spouse' if ctx.spouse_retired and not ctx.primary_retired else 'primary'
        fill = {retiree: (ws.drawdown_bracket_target, ws.drawdown_bracket_fill_base)}
    # Nothing is withdrawn yet. A sale earlier in the year counts (#787).
    incomes = {role: pension_and_sales(ws, role) for role in fill}
    # No target is no limit. Without a base, the room starts from the income besides OAS.
    sold = {role: ws.sale_income_by_owner[role].besides_oas
            if role in ws.sale_income_by_owner else 0.0 for role in fill}
    bracket_room = {
        role: max(0.0, target - (incomes[role].besides_oas if base is None
                                 else base + sold[role]))
        for role, (target, base) in fill.items() if target is not None}
    # Issue #1002: the LIF statutory maximum caps the DISCRETIONARY LIF draw
    # so the forced minimum (apply_lira_lif, already taken and recorded on
    # ws.lif_withdrawal) + this discretionary draw never exceed the annual
    # statutory ceiling (ws.lif_maximum_withdrawal, computed on the opening/
    # converted LIF balance by apply_lira_lif). The ceiling is the RESIDUAL
    # room after the forced slice; ``lif_maximum_withdrawal`` is 0.0 in a year
    # with no LIF activity, so the cap binds at 0 and any 'lif' draw falls
    # through to the next source -- a hard zero, not a fallback (DP#32). Only
    # passed when the drawdown order actually contains the 'lif' token, so a
    # household with no LIF in its order (the default/golden path) never opts
    # into the cap (None disables, DP#13) and the path is byte-identical to
    # pre-#1002.
    lif_discretionary_ceiling = None
    if 'lif' in order:
        lif_discretionary_ceiling = max(
            0.0, ws.lif_maximum_withdrawal - ws.lif_withdrawal)
    # Issue #140: the capital-loss carry-forward pool leads the non-reg
    # draw's taxable slice tax-free -- the pool's cash value, realized where
    # the engine can actually re-price a gain. Each adult's own balance shelters
    # their own gain. This is the year's first sale that uses it. A capital loss shelters capital
    # gains only: the RRSP/RRIF/LIF sources' ordinary-income slices are
    # deliberately NOT offset.
    plan = plan_drawdown_net(
        ws.drawdown_net_target, order, draw_canada, ws.new_nonreg_bal,
        ws.new_nonreg_acb, tax_of_the_year(ws, ctx), incomes,
        bracket_room=bracket_room,
        oas_booked=ws.oas_taken_back_by_owner,
        lif_max_withdrawal=lif_discretionary_ceiling,
        cg_loss_offset=ws.opening_capital_loss_carryforward,
        rrif_owners=rrif_owners(ws))

    ws.drawdown_total = plan.total_withdrawn
    ws.drawdown_taxable = plan.taxable_withdrawn
    ws.drawdown_net_delivered = plan.net_delivered
    # Issue #754: surface the raw realized capital gain the non-reg disposition
    # crystallized (proceeds - ACB, 100%). The taxable slice of it is already in
    # plan.taxable_withdrawn at the cg_inclusion rate; this is the pre-inclusion
    # figure the year-end AMT base reads.
    ws.drawdown_realized_capital_gain = plan.realized_capital_gain
    # Issue #140: apart from the gain, because the minimum tax reads that one and a loss
    # counts only once it is allowed.
    ws.drawdown_realized_capital_loss = plan.realized_capital_loss
    if plan.realized_loss_owner:
        record_sale_loss(ws, plan.realized_loss_owner, -plan.realized_capital_loss,
                         -plan.balance_deltas['non_reg_balance'], 'non_reg')
    # Issue #140: fold the draw's sheltered slice into the year's pricing
    # consumption: the `capital_loss` rule lowers the pool by this much.
    ws.cg_loss_offset_used = dict(plan.cg_loss_offset_used)
    record_withdrawal_tax(ws, plan.tax_by_owner)

    # Issue #825: what the draw added to each adult's income, so that the forced RRIF
    # minimum (apply_rrif_minimum, later in the fold) is taxed on top of it.
    ws.drawdown_income_by_owner = plan.income_added
    for role, amount in plan.oas_clawback_by_owner.items():
        _add(ws.oas_taken_back_by_owner, role, amount)

    # Issue #363 PR 2: book the OAS clawback the taxable draw triggered. The
    # draw grossed up to REPLACE the clawed OAS (plan.net_delivered already
    # includes it), so reduce booked OAS income by the recovery tax and raise
    # the net target by the same amount. This is SINGLE-COUNT and cash-flow
    # neutral in the solvency identity (apply_solvency): available adds
    # drawdown_net_delivered (+clawback) and oas_income (-clawback), which
    # cancel — the real effect is the larger gross leaving the RRSP (money
    # conservation: the extra gross is drawn and remitted, and target ==
    # delivered so check_drawdown_meets_net_target still holds to the dollar).
    if plan.oas_clawback > 0:
        ws.oas_income -= plan.oas_clawback
        ws.drawdown_net_target += plan.oas_clawback

    for key, delta in plan.balance_deltas.items():
        if key == 'non_reg_balance':
            # A sale takes the cost of what was sold, not the amount received:
            # the average cost of the rest doesn't change (CRA guide T4037).
            # The plan caps the gain at the proceeds, so a negative cost (#645)
            # stays as it is: raising it would leave some gain untaxed.
            ws.new_nonreg_acb += min(0.0, ws.new_nonreg_acb * (delta / ws.new_nonreg_bal))
            ws.new_nonreg_bal += delta
        elif key == 'tfsa_primary_balance':
            ws.new_tfsa_p_bal += delta
        elif key == 'tfsa_spouse_balance':
            ws.new_tfsa_sp_bal += delta
        elif key == 'rrsp_balance':
            ws.new_rrsp_bal += delta
            ws.spend_draw_primary_rrsp += -delta
        elif key == 'spousal_rrsp_balance':
            ws.new_spousal_rrsp_bal += delta
            ws.spend_draw_spouse_rrsp += -delta
        elif key == 'spouse_rrsp_balance':
            ws.new_spouse_rrsp_bal += delta
            ws.spend_draw_spouse_rrsp += -delta
        elif key == 'lif_balance':
            ws.new_lif_balance += delta
            ws.lif_drawn_by_owner = {_KEY_OWNER[key]: -delta}
        elif key == 'lira_balance':
            ws.new_lira_balance += delta
        elif key == 'fhsa_balance':
            ws.new_fhsa_bal += delta

    # What this delivers short of the target is settled with the forced minimums, in
    # _settle_rrif_spending_slice, because the same savings may have to pay for both.
    return plan.total_withdrawn > 0


def _price_the_minimum_above_earlier_sales(ws: YearWorkingState, ctx: RuleContext) -> None:
    """Issue #787: the forced minimum was counted on before anything was sold. A home sold with
    a gain, or investments sold for interest or for a loan, raise its tax, and the planned
    withdrawal covers the difference.

    It doesn't cover the OAS that the minimum takes back. No year does, with a sale or
    without: that needs the minimum and the withdrawal priced together."""
    if not ws.sale_income_by_owner or not ws.expected_minimum_by_owner:
        return
    from rules_registered_plans import lif_minimum_of
    minimum = ws.expected_minimum_by_owner
    from_lif = {role: lif_minimum_of(ws.forced_lif_by_owner, role) for role in minimum}
    interest = {'primary': ws.interest_in_pension_base, 'spouse': 0.0}
    without = forced_minimum_tax(
        ws, ctx, {role: pension_income(ws, role, interest[role]) for role in minimum},
        minimum, from_lif)
    # Nothing is withdrawn yet, so this adds the earlier sales alone.
    above = forced_minimum_tax(
        ws, ctx, {role: pension_and_sales(ws, role) for role in minimum}, minimum, from_lif)
    ws.forced_rrif_after_tax -= sum(
        above[role].income_tax - without[role].income_tax for role in minimum)
    ws.drawdown_net_target = max(
        0.0, ws.drawdown_net_target_pre_rrif - ws.forced_rrif_after_tax)


def income_before_the_withdrawal(ws: YearWorkingState, ctx: RuleContext, role: str,
                                 interest: float) -> 'Income':
    """What a sale made before the planned withdrawal is taxed on top of: ``role``'s pensions
    or taxable pay, less ``interest`` that they deduct, and the year's earlier sales."""
    from countries.canada.withdrawal_tax import Income
    if ctx.primary_retired if role == 'primary' else ctx.spouse_retired:
        income = pension_income(ws, role)
        income = income.plus('interest_paid', min(interest, income.besides_oas))
    else:
        income = Income(pay=_pay_after_deductions(ws, ctx, role, interest))
    return income + ws.sale_income_by_owner[role] if role in ws.sale_income_by_owner else income


def _pay_after_deductions(ws: YearWorkingState, ctx: RuleContext, role: str,
                          interest: float) -> float:
    pay = ctx.primary_taxable_income if role == 'primary' else ctx.spouse_taxable_income
    return max(0.0, pay - ws.rrsp_deducted_by_owner.get(role, 0.0) - interest)


def pension_and_sales(ws: YearWorkingState, role: str) -> 'Income':
    """``role``'s pensions, less the interest that they absorbed, the planned withdrawal once
    it is made, and the year's other sales."""
    income = pension_income(ws, role, ws.interest_in_pension_base if role == 'primary' else 0.0)
    for taken_out in (ws.drawdown_income_by_owner, ws.sale_income_by_owner):
        if role in taken_out:
            income += taken_out[role]
    return income


def income_so_far(ws: YearWorkingState, ctx: RuleContext, role: str) -> 'Income':
    """Issue #691: the income that ``role``'s sales after the planned withdrawal are taxed on
    top of.

    A retired adult starts from QPP and pension, as the planned withdrawal does. A
    working adult starts from this year's taxable income, less the RRSP deductions
    claimed and the interest deducted. Both add what the year already took out or
    sold for them.

    What this leaves out, as the planned withdrawal does: a retired adult's rent, loan
    interest received and RRSP deductions, and Quebec's limit on the interest that a
    borrower deducts."""
    income = pension_and_sales(ws, role)
    if not (ctx.primary_retired if role == 'primary' else ctx.spouse_retired):
        # The first adult is the one who deducts the interest.
        interest = ws.sm_interest_deduction if role == 'primary' else 0.0
        income = income._replace(qpp_cpp=0.0, employer_pension=0.0, interest_paid=0.0,
                                 pay=_pay_after_deductions(ws, ctx, role, interest))
    return income.plus('rrif_or_lif', ws.forced_taxable_by_owner.get(role, 0.0))


def rrif_owners(ws: YearWorkingState) -> FrozenSet[str]:
    """The adults who must withdraw a RRIF minimum this year. The engine asks for none while
    an adult still works, whatever their age."""
    rates = {'primary': ws.rrif_min_rate_primary, 'spouse': ws.rrif_min_rate_spouse}
    return frozenset(role for role, rate in rates.items() if rate > 0)


def _add(by_owner: dict, role: str, amount: float) -> None:
    by_owner[role] = amount + (by_owner[role] if role in by_owner else 0.0)


def _settle_rrif_spending_slice(ws: YearWorkingState, ctx: RuleContext) -> None:
    """Record what the planned withdrawals and the forced minimums left unpaid.

    **The withdrawals' own gap (#707, #712).** They can deliver less than their
    target. When an emergency sale of what is left can pay for everything still
    missing, the savings didn't run out and nothing is recorded. Otherwise the whole
    gap is, even if that sale pays a part of it: the field says what the planned
    withdrawals didn't cover, and the cash check says what stayed unpaid.

    **The forced minimum's slice (#491)**, the part of the netted forced-RRIF slice
    that never reached spending:

    ``apply_retirement_income`` (#1001) priced the forced minimum's after-tax
    proceeds off the OPENING balance and subtracted them from
    ``drawdown_net_target``, so the discretionary drawdown was sized to the
    REST of the spending need. The netted amount is
    ``min(forced_rrif_after_tax, drawdown_net_target_pre_rrif)``. Whatever of
    it ``apply_rrif_minimum`` could not deliver to spending
    (``rrif_after_tax_to_spending``) is spending the household asked for and
    did not get: ``rrif_slice_unfunded``.

    That gap is a decumulation shortfall exactly like the drawdown's own
    ``target - delivered`` gap (#707), and it is added to
    ``drawdown_shortfall``. Before #491, the drawdown compared delivered against
    the already-netted target, recorded nothing, and a year that ran out of
    money on the missing slice was ``ruined`` in the solvency summary but not
    ``exhausted`` in the drawdown summary.

    **How much of the gap is unmet (#537).** The slice is a NET (after-tax)
    spending need, so what closes it is the AFTER-TAX proceeds of whatever
    remains -- not the gross balance. A year whose remaining drawable balance is
    positive but too small for the slice bears only the difference: the balance
    is liquidated and its tax is paid, and what that liquidation could not
    deliver is what the household went without. Booking the gross gap would
    over-state unmet spending by the tax on the liquidation; booking nothing
    (the pre-#537 ``<= 1.0`` gate, which only caught a FULLY emptied drawdown)
    under-states it to zero and lets the two summaries disagree about the same
    year. So the remaining balance is priced by the emergency sale itself
    (``rules_solvency.plan_sale``, DP#9: one spelling), and the uncovered
    remainder is what gets booked. When nothing is left to sell, that
    remainder is the whole gap.

    The emergency reserve, the deposit and the credit facility are deliberately NOT among
    those pools: this field says what the withdrawals left. The cash check counts
    them, so a gap they cover isn't ``exhausted`` (issue #805, see
    ``decumulation.summarize_drawdown_shortfall``)."""
    netted = min(ws.forced_rrif_after_tax, ws.drawdown_net_target_pre_rrif)
    unfunded = max(0.0, netted - ws.rrif_after_tax_to_spending)
    ws.rrif_slice_netted = netted
    ws.rrif_slice_unfunded = unfunded
    gap = max(0.0, ws.drawdown_net_target - ws.drawdown_net_delivered)
    gap, slice_ = (amount if amount > SPENDING_GAP_ROUNDING else 0.0 for amount in (gap, unfunded))
    if gap + slice_ <= 0:
        return
    # Issue #537: partial coverage. Price the sale of what is left and book only
    # what it cannot deliver, with the cash check's own tolerance of 1e-6, so a
    # balance that covers the slice exactly does not book a 1e-12 shortfall and
    # turn a covered year into an "exhausted" one.
    from rules_solvency import cash_from, plan_sale

    cash = cash_from(plan_sale(ws, ctx, gap + slice_))
    # Issue #537: what the liquidation of the remaining balance delivers toward
    # the slice. Carried on the year so ``trajectory_invariants`` can subtract it
    # from the gap it expects instead of calling this correctly-sized shortfall
    # wrong; see its ``drawdown_shortfall_surfaced`` docstring.
    if gap + slice_ - cash <= 1e-6:
        ws.rrif_slice_covered = slice_
        return
    ws.rrif_slice_covered = min(slice_, cash)
    ws.drawdown_shortfall = gap + slice_ - ws.rrif_slice_covered


@rule('rrif_minimum')
def apply_rrif_minimum(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Force out the mandatory RRIF minimum (CRA T4040 age factor x the
    OPENING Jan-1 balance) beyond whatever the spending drawdown already
    took. Depends on ``retirement_drawdown`` (spend_draw_*) and every
    growth rule (the forced excess is reinvested into the grown non-reg
    balance) -- runs last because it needs both.

    Issue #491: when ``apply_retirement_income`` netted the minimum's
    after-tax proceeds out of the drawdown target (#1001,
    ``forced_rrif_after_tax > 0``), the discretionary draw was sized to the
    spending need LESS that slice. Its RRSP withdrawals then fund the rest of
    the need, not the minimum, so they are not credited against it: the
    whole minimum is forced (up to the balance left), and its after-tax slice
    reaches spending as the netting assumed. Crediting the discretionary draw
    against the minimum in that case dropped the netted slice: the household
    received ``target - slice`` and the solvency waterfall force-sold assets
    for the rest, at the flat marginal rate.

    Issue #601: the LIF minimum, already taken out of its account by
    ``lira_lif``, is settled here too: one price, one spending slice and one
    reinvestment for all forced cash. It stays out of ``drawdown_total`` and
    ``drawdown_taxable``, because income and the minimum tax add
    ``lif_withdrawal`` themselves.
    """
    # The discretionary RRSP draw counts toward the minimum only when the
    # target was NOT netted by it (no RRIF slice was assumed to arrive).
    target_netted = ws.forced_rrif_after_tax > 0.0
    credit_primary = 0.0 if target_netted else ws.spend_draw_primary_rrsp
    credit_spouse = 0.0 if target_netted else ws.spend_draw_spouse_rrsp
    forced_primary = 0.0
    forced_spouse = 0.0
    if ws.rrif_min_rate_primary > 0 and ws.new_rrsp_bal > 0:
        min_primary = ws.opening_rrsp_balance * ws.rrif_min_rate_primary
        forced = max(0.0, min_primary - credit_primary)
        forced = min(forced, ws.new_rrsp_bal)
        ws.new_rrsp_bal -= forced
        forced_primary += forced
    if ws.rrif_min_rate_spouse > 0:
        min_spouse = (ws.opening_spouse_rrsp_balance + ws.opening_spousal_rrsp_balance) * ws.rrif_min_rate_spouse
        forced = max(0.0, min_spouse - credit_spouse)
        take_spouse = min(forced, ws.new_spouse_rrsp_bal)
        ws.new_spouse_rrsp_bal -= take_spouse
        take_spousal = min(forced - take_spouse, ws.new_spousal_rrsp_bal)
        ws.new_spousal_rrsp_bal -= take_spousal
        forced_spouse += take_spouse + take_spousal

    forced_rrif_total = forced_primary + forced_spouse
    ws.forced_rrif_total = forced_rrif_total
    forced_total = forced_rrif_total + ws.lif_withdrawal
    if forced_total <= 0:
        _settle_rrif_spending_slice(ws, ctx)
        return False

    ws.drawdown_total += forced_rrif_total
    ws.drawdown_taxable += forced_rrif_total

    # Issue #825: price the tax on the forced RRIF minimum through the SAME
    # progressive re-bracketing (#363 PR 1) + OAS-clawback (#363 PR 2) machinery
    # the discretionary drawdown uses, per spouse (#363 PR 4) — not the old flat
    # placeholder rate that skipped the clawback. Each spouse's forced slice
    # re-brackets on top of that spouse's own already-recognized income (CPP /
    # pension + the discretionary taxable draw), and books the INCREMENTAL OAS
    # recovery tax it triggers as reduced OAS income (mirroring the discretionary
    # path's `ws.oas_income -= plan.oas_clawback`). The after-income-tax proceeds
    # are reinvested in non-reg; the clawback is a real reduction in OAS income.
    from rules_registered_plans import lif_minimum_of
    lif_p = lif_minimum_of(ws.forced_lif_by_owner, 'primary')
    lif_s = lif_minimum_of(ws.forced_lif_by_owner, 'spouse')
    forced = {'primary': forced_primary + lif_p, 'spouse': forced_spouse + lif_s}
    taxes = forced_minimum_tax(
        ws, ctx, {role: pension_and_sales(ws, role) for role in forced}, forced,
        {'primary': lif_p, 'spouse': lif_s})

    # Issue #691: an emergency sale later this year starts above all this.
    ws.forced_taxable_by_owner = forced
    record_withdrawal_tax(ws, {role: tax.income_tax for role, tax in taxes.items()})
    for role, tax in taxes.items():
        _add(ws.oas_taken_back_by_owner, role, tax.oas_given_back)

    income_tax = sum(tax.income_tax for tax in taxes.values())
    oas_clawback = sum(tax.oas_given_back for tax in taxes.values())
    after_tax_cash = max(0.0, forced_total - income_tax)
    # Issue #1001: the after-tax cash funds the net spending need FIRST (up to
    # the pre-RRIF shortfall priced in apply_retirement_income), and only the
    # EXCESS is reinvested into non-reg. The spending-funded slice flows to the
    # cash-flow identity via ws.rrif_after_tax_to_spending (added to solvency
    # `available`), replacing the discretionary TFSA draw that used to fund it.
    # Money is conserved: the RRIF gross leaves the RRSP, the income tax leaves
    # the household, the spending slice is consumed by spending, and the excess
    # reinvests into non-reg — the discretionary draw is smaller by the spending
    # slice, so TFSA stays higher (the wealth gain the fix produces).
    to_spending = min(after_tax_cash, ws.drawdown_net_target_pre_rrif)
    reinvest = after_tax_cash - to_spending
    ws.rrif_after_tax_to_spending = to_spending
    ws.forced_withdrawal_tax = income_tax
    before = ws.new_nonreg_bal
    ws.new_nonreg_bal += reinvest
    # Read from the account, so the yearly check sees what really arrived (#601).
    ws.forced_withdrawal_reinvested = ws.new_nonreg_bal - before
    ws.new_nonreg_acb += reinvest
    if oas_clawback > 0:
        ws.oas_income -= oas_clawback
    _settle_rrif_spending_slice(ws, ctx)
    return True
