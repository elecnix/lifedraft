"""Decumulation rules: the discretionary draw, and the one the statute forces.

``rrif_minimum`` runs first: it takes the RRIF minimum out (#574), taxes it with the
LIF's on each adult's own income (#825), and pays spending with what is left (#1001).
``retirement_drawdown`` then withdraws what is still missing, in the declared order,
taxed on top of it (#508).

Both price against POST-growth balances, so both run after every growth rule.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, FrozenSet

from decumulation import SPENDING_GAP_ROUNDING
from rule_registry import RuleContext, YearWorkingState, rule
from rules_retirement_income import pension_income, tax_of_the_year

if TYPE_CHECKING:
    from countries.canada.withdrawal_tax import Income


def _deduct_the_interest(ws: YearWorkingState, ctx: RuleContext) -> None:
    """Take the interest of investment loans off the first adult's retirement income, before
    any withdrawal is taxed."""
    # Issue #1033: route the s.20(1)(c) investment-interest deduction THROUGH
    # the OAS-clawback base and the draw's progressive base. Placed BEFORE the
    # tax of the forced minimum, which reads the reduced base, and whether or not
    # a planned withdrawal follows. Gated on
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
    # ``retirement_income`` against the un-reduced base, so only the
    # tax it saves on a forced minimum lowers the shortfall (#508); (c) the QC-CAPPED slice (``qc_deductible``) and its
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


@rule('retirement_drawdown')
def apply_retirement_drawdown(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Draw from registered/non-reg accounts (per ``drawdown_order``) to
    cover the NET spending need not met by CPP/OAS/pension
    (issues #294/#363/#579). Depends on every growth/contribution rule
    above -- it prices against POST-growth balances.
    """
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
    for role, amount in ws.forced_taxable_by_owner.items():
        if role in sold:
            sold[role] += amount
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
    # the engine can actually re-price a gain. The offset available is the
    # pool carried in minus what pricing earlier in the year already
    # consumed (0.0 in a no-pool year -- the golden path -- so the draw is
    # priced byte-identically, DP#32). A capital loss shelters capital
    # gains only: the RRSP/RRIF/LIF sources' ordinary-income slices are
    # deliberately NOT offset.
    cg_loss_offset = max(
        0.0, ws.opening_capital_loss_carryforward - ws.cg_loss_offset_used)
    plan = plan_drawdown_net(
        ws.drawdown_net_target, order, draw_canada, ws.new_nonreg_bal,
        ws.new_nonreg_acb, tax_of_the_year(ws, ctx), incomes,
        bracket_room=bracket_room,
        oas_booked=ws.oas_taken_back_by_owner,
        lif_max_withdrawal=lif_discretionary_ceiling,
        cg_loss_offset=cg_loss_offset,
        rrif_owners=rrif_owners(ws))

    # The forced minimum is already in both.
    ws.drawdown_total += plan.total_withdrawn
    ws.drawdown_taxable += plan.taxable_withdrawn
    ws.drawdown_net_delivered = plan.net_delivered
    # Issue #754: surface the raw realized capital gain the non-reg disposition
    # crystallized (proceeds - ACB, 100%). The taxable slice of it is already in
    # plan.taxable_withdrawn at the cg_inclusion rate; this is the pre-inclusion
    # figure the year-end AMT base reads.
    ws.drawdown_realized_capital_gain = plan.realized_capital_gain
    # Issue #140: fold the draw's sheltered slice into the year's pricing
    # consumption, so the `capital_loss` rule settles the pool against only
    # the NOT-yet-sheltered position (the sheltered slice is consumed once).
    ws.cg_loss_offset_used += plan.cg_loss_offset_used

    # What the draw added to each adult's income, for the sales that come after it.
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
            # Below its cost, the plan reports a gain of 0, so the cost falls by
            # the amount received and the whole loss stays in the pot (#140).
            # The plan caps the gain at the proceeds, so a negative cost (#645)
            # stays as it is: raising it would leave some gain untaxed.
            ws.new_nonreg_acb += max(
                delta, min(0.0, ws.new_nonreg_acb * (delta / ws.new_nonreg_bal)))
            ws.new_nonreg_bal += delta
        elif key == 'tfsa_primary_balance':
            ws.new_tfsa_p_bal += delta
            ws.tfsa_withdrawn_by_owner['primary'] -= delta
        elif key == 'tfsa_spouse_balance':
            ws.new_tfsa_sp_bal += delta
            ws.tfsa_withdrawn_by_owner['spouse'] -= delta
        elif key == 'rrsp_balance':
            ws.new_rrsp_bal += delta
        elif key == 'spousal_rrsp_balance':
            ws.new_spousal_rrsp_bal += delta
        elif key == 'spouse_rrsp_balance':
            ws.new_spouse_rrsp_bal += delta
        elif key == 'lif_balance':
            ws.new_lif_balance += delta
            ws.lif_drawn_by_owner = {_KEY_OWNER[key]: -delta}
        elif key == 'lira_balance':
            ws.new_lira_balance += delta
        elif key == 'fhsa_balance':
            ws.new_fhsa_bal += delta

    _record_what_is_missing(ws, ctx)
    return plan.total_withdrawn > 0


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


def pension_and_earlier_sales(ws: YearWorkingState, role: str) -> 'Income':
    """``role``'s pensions, less the interest that they absorbed, and what was sold for them
    before the withdrawals."""
    income = pension_income(ws, role, ws.interest_in_pension_base if role == 'primary' else 0.0)
    return income + ws.sale_income_by_owner[role] if role in ws.sale_income_by_owner else income


def pension_and_sales(ws: YearWorkingState, role: str) -> 'Income':
    """The same, with the forced minimums and the planned withdrawal."""
    income = pension_and_earlier_sales(ws, role).plus(
        'rrif_or_lif', ws.forced_taxable_by_owner.get(role, 0.0))
    return (income + ws.drawdown_income_by_owner[role]
            if role in ws.drawdown_income_by_owner else income)


def income_so_far(ws: YearWorkingState, ctx: RuleContext, role: str) -> 'Income':
    """Issue #691: the income that ``role``'s sales after the planned withdrawal are taxed on
    top of.

    A retired adult starts from QPP and pension, as the planned withdrawal does. A
    working adult starts from this year's taxable income, less the RRSP deductions
    claimed and the interest deducted. Both add what the year already took out or
    sold for them.

    What this leaves out, as the planned withdrawal does: a retired adult's rent, loan
    interest received, and Quebec's limit on the interest that a borrower deducts. A
    retired adult's waiting RRSP deductions come off when the sale is taxed (``BracketTax``)."""
    income = pension_and_sales(ws, role)
    if not (ctx.primary_retired if role == 'primary' else ctx.spouse_retired):
        # The first adult is the one who deducts the interest.
        interest = ws.sm_interest_deduction if role == 'primary' else 0.0
        income = income._replace(qpp_cpp=0.0, employer_pension=0.0, interest_paid=0.0,
                                 pay=_pay_after_deductions(ws, ctx, role, interest))
    return income


def rrif_owners(ws: YearWorkingState) -> FrozenSet[str]:
    """The adults who must withdraw a RRIF minimum this year. The engine asks for none while
    an adult still works, whatever their age."""
    rates = {'primary': ws.rrif_min_rate_primary, 'spouse': ws.rrif_min_rate_spouse}
    return frozenset(role for role, rate in rates.items() if rate > 0)


def _add(by_owner: dict, role: str, amount: float) -> None:
    by_owner[role] = amount + (by_owner[role] if role in by_owner else 0.0)


def _record_what_is_missing(ws: YearWorkingState, ctx: RuleContext) -> None:
    """Record what the planned withdrawals left unpaid (#707, #712).

    They can bring less than their target. When an emergency sale of what is left can pay
    for all of it, the savings didn't run out and nothing is recorded. Otherwise the whole
    gap is, even if that sale pays a part of it: the field says what the planned
    withdrawals didn't cover, and the cash check says what stayed unpaid."""
    gap = ws.drawdown_net_target - ws.drawdown_net_delivered
    if gap <= SPENDING_GAP_ROUNDING:
        return
    from rules_solvency import cash_from, plan_sale
    if gap - cash_from(plan_sale(ws, ctx, gap)) > 1e-6:
        ws.drawdown_shortfall = gap


@rule('rrif_minimum')
def apply_rrif_minimum(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Take the RRIF minimum out: the year's rate times the balance on January 1.

    It comes before the planned withdrawal, because the law asks for it whatever the
    household needs. So its tax is known, and what it leaves pays for spending first. The
    planned withdrawal is then priced on top of it, for what is still missing (#508).

    ``lira_lif`` already took the LIF minimum out of its account. It is taxed and spent
    here too (#601)."""
    from countries.canada.withdrawal_tax import added_tax
    from rules_registered_plans import lif_minimum_of, working_income_under_lif
    _deduct_the_interest(ws, ctx)
    primary_due = min(ws.new_rrsp_bal, ws.opening_rrsp_balance * ws.rrif_min_rate_primary)
    ws.new_rrsp_bal -= primary_due
    # The second adult's own RRIF first, then the one the first adult paid into.
    spouse_due = ws.rrif_min_rate_spouse * (
        ws.opening_spouse_rrsp_balance + ws.opening_spousal_rrsp_balance)
    own = min(ws.new_spouse_rrsp_bal, spouse_due)
    ws.new_spouse_rrsp_bal -= own
    spousal = min(ws.new_spousal_rrsp_bal, spouse_due - own)
    ws.new_spousal_rrsp_bal -= spousal
    from_rrif = {'primary': primary_due, 'spouse': own + spousal}

    ws.forced_rrif_total = sum(from_rrif.values())
    forced_total = ws.forced_rrif_total + ws.lif_withdrawal
    if forced_total <= 0:
        return False
    ws.drawdown_total += ws.forced_rrif_total
    ws.drawdown_taxable += ws.forced_rrif_total

    from_lif = {role: lif_minimum_of(ws.forced_lif_by_owner, role) for role in from_rrif}
    forced = {role: from_rrif[role] + from_lif[role] for role in from_rrif}
    before = {role: pension_and_earlier_sales(ws, role).plus(
        'pay', working_income_under_lif(ctx, role, from_lif[role])) for role in forced}
    taxes = added_tax(tax_of_the_year(ws, ctx), before,
                      {role: before[role].plus('rrif_or_lif', forced[role]) for role in forced})
    ws.forced_taxable_by_owner = forced
    for role, tax in taxes.items():
        _add(ws.oas_taken_back_by_owner, role, tax.oas_given_back)
    oas_back = sum(tax.oas_given_back for tax in taxes.values())
    ws.oas_income -= oas_back
    ws.forced_withdrawal_tax = sum(tax.income_tax for tax in taxes.values())
    cash = max(0.0, forced_total - ws.forced_withdrawal_tax)

    # The OAS it takes back is missing from what the pensions pay, so it is part of the need.
    need = max(0.0, ws.drawdown_net_target + oas_back - ws.pension_left_over)
    ws.rrif_after_tax_to_spending = min(cash, need)
    ws.drawdown_net_target = need - ws.rrif_after_tax_to_spending
    reinvest = cash - ws.rrif_after_tax_to_spending
    balance = ws.new_nonreg_bal
    ws.new_nonreg_bal += reinvest
    # Read from the account, so the yearly check sees what really arrived (#601).
    ws.forced_withdrawal_reinvested = ws.new_nonreg_bal - balance
    ws.new_nonreg_acb += reinvest
    return True
