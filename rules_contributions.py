"""Contribution-side rules: what goes INTO the registered plans, and the room.

``contributions`` (clamp + book the year's RRSP/TFSA/non-reg allocation),
``rrsp_ledger`` (the dated contribution ledger DP#19 tracks basis from),
``rrsp_deduction`` (when the deduction is actually claimed, incl. deduct-later
staggering), ``fhsa``, and ``contribution_room`` (next year's accrual).

Split out of ``simulation_rules.py``; the rule bodies are unchanged. They stay
together because they are the same side of the same accounts -- money in, and
the room that bounds it -- and they run adjacent in ``RULE_ORDER`` except for
``fhsa``/``contribution_room``, whose positions are unchanged.
"""

from __future__ import annotations

from typing import Dict

from tax_data import default_tax_provider

from rule_registry import RuleContext, YearWorkingState, rule
from rules_growth import _blended_pot_rate, _record_foreign_withholding_tax

# Issue #587: a gap below half a cent is rounding, not a refusal. The allocator
# and the clamp below subtract the same room in a different order, and a year can
# add up a lump sum, withdrawn cash and savings, so a contribution that fits its
# room can exceed it by about 1e-12 dollars, or 1e-8 with amounts thousands of
# times larger. Reordering the subtractions does not remove that, because the
# additions round too. A cent is the smallest amount a person can contribute, so
# half of one is far from both a real refusal and the residue.
_SMALLEST_REFUSAL = 0.005


def _refused(declared: float, booked: float) -> float:
    """The part of ``declared`` the room clamp declined, 0.0 when it is residue."""
    gap = declared - booked
    return 0.0 if 0 < gap < _SMALLEST_REFUSAL else gap


@rule('contributions')
def apply_contributions(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Clamp this year's allocations to available room and book them.

    First rule in the fold: every later rule (deduction, HELOC tracing,
    growth) reads the post-contribution balances/rooms this rule produces.
    """
    combined_rrsp_room = max(0, ws.opening_rrsp_room)
    p_rrsp_actual = min(ws.p_rrsp, combined_rrsp_room)
    remaining_rrsp_room = combined_rrsp_room - p_rrsp_actual
    s_rrsp_actual = min(ws.s_rrsp, remaining_rrsp_room)
    remaining_rrsp_room -= s_rrsp_actual
    sp_rrsp_actual = min(ws.sp_rrsp, max(0, ws.opening_spouse_rrsp_room))
    p_tfsa_actual = min(ws.p_tfsa, max(0, ws.opening_tfsa_primary_room))
    sp_tfsa_actual = min(ws.sp_tfsa, max(0, ws.opening_tfsa_spouse_room))

    # Issue #170 (DP#32): a declared contribution above room is a FACT, not an
    # absence -- record what was refused instead of letting the min() clamp
    # drop it silently. The booked amounts are unchanged (the clamp still
    # bounds what enters the plan); this only makes the refusal VISIBLE, on
    # the working state, every YearResult, and the model_fidelity caveat.
    ws.rrsp_refused_own = _refused(ws.p_rrsp, p_rrsp_actual)
    ws.rrsp_refused_spousal = _refused(ws.s_rrsp, s_rrsp_actual)
    # Issue #176: the spouse's OWN declaration is a third, separate declared
    # line -- an over-room slice here gets its own refused field, mirroring
    # #170 exactly. Booked amounts unchanged (the clamp still bounds what
    # enters the plan); this only makes the refusal VISIBLE.
    ws.spouse_rrsp_refused = _refused(ws.sp_rrsp, sp_rrsp_actual)

    ws.p_rrsp_actual = p_rrsp_actual
    ws.s_rrsp_actual = s_rrsp_actual
    ws.sp_rrsp_actual = sp_rrsp_actual
    ws.p_tfsa_actual = p_tfsa_actual
    ws.sp_tfsa_actual = sp_tfsa_actual

    ws.new_rrsp_bal = ws.opening_rrsp_balance + p_rrsp_actual
    ws.new_spousal_rrsp_bal = ws.opening_spousal_rrsp_balance + s_rrsp_actual
    ws.new_spouse_rrsp_bal = ws.opening_spouse_rrsp_balance + sp_rrsp_actual
    ws.new_tfsa_p_bal = ws.opening_tfsa_primary_balance + p_tfsa_actual
    ws.new_tfsa_sp_bal = ws.opening_tfsa_spouse_balance + sp_tfsa_actual
    ws.new_nonreg_bal = ws.opening_non_reg_balance + ws.non_reg_alloc
    ws.new_nonreg_acb = ws.opening_non_reg_acb + ws.non_reg_alloc

    ws.new_rrsp_room = max(0, remaining_rrsp_room)
    ws.new_spousal_rrsp_room = 0  # Spousal RRSP shares primary's room
    ws.new_spouse_rrsp_room = max(0, ws.opening_spouse_rrsp_room - sp_rrsp_actual)
    ws.new_tfsa_p_room = max(0, ws.opening_tfsa_primary_room - p_tfsa_actual)
    ws.new_tfsa_sp_room = max(0, ws.opening_tfsa_spouse_room - sp_tfsa_actual)

    return (p_rrsp_actual + s_rrsp_actual + sp_rrsp_actual
            + p_tfsa_actual + sp_tfsa_actual + ws.non_reg_alloc) > 0

@rule('rrsp_ledger')
def apply_rrsp_ledger(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Track this year's RRSP contributions in the per-contribution ledger
    (DP#19: deduction timing is recorded per contribution, not assumed).
    Depends on ``contributions`` for the *_actual amounts.
    """
    from rrsp_ledger import RRSPListLedger

    # Issue #1059: the ledger entries are flat dicts of scalars (year, amount,
    #    role, deducted, deduction_year, deduction_marginal_rate) -- no nested
    #    containers.  Downstream mutates entries in place (claim_useful_deductions
    #    sets e['deducted']=True; claim_deferred_deduction adjusts entry['amount']),
    #    so each dict MUST be a fresh copy to avoid corrupting the prior year's
    #    state (DP#26).  But deepcopy is overkill: a shallow dict copy per entry
    #    ({**e}) is enough because all values are immutable scalars.
    #    Verified: grep opening_rrsp_ledger.append/extend/[..]= -> empty;
    #    only .add_contribution (appends a new dict) and .claim_* (mutates
    #    existing entries' scalar values) touch the ledger after this point.
    new_ledger = RRSPListLedger([{**e} for e in ws.opening_rrsp_ledger])
    # Issue #488: the slices of this year's booked amounts that are DECLARED
    # one-off contributions whose deduction the contributor deferred. Each
    # becomes its own entry, claimable only from its declared year; the rest
    # of the booked amount is an ordinary entry, exactly as before. Absent key
    # = nothing declared this year (every caller but simulate_year, and every
    # household without registered_contributions[]).
    deferred = ctx.allocations.get('_declared_rrsp_deferred', ())
    fired = False
    # Issue #576: an RRSP/RRSP-spousal slice of a study-year RESP withdrawal
    # was reinvested by the `resp` rule before this one. Fold it into the
    # booked amount so the contribution enters the ledger and is deductible in
    # its contribution year, without making `resp` a second writer of the
    # contribution fields themselves.
    resp_extra = {
        'primary': ws.resp_reinvestment.get('primary_rrsp', 0.0),
        'spousal': ws.resp_reinvestment.get('spousal_rrsp', 0.0),
        'spouse': ws.resp_reinvestment.get('spouse_rrsp', 0.0),
    }
    for role, booked in (('primary', ws.p_rrsp_actual),
                         ('spousal', ws.s_rrsp_actual),
                         ('spouse', ws.sp_rrsp_actual)):
        if booked <= 0 and resp_extra[role] <= 0:
            continue
        fired = True
        # The declared contribution reserved its room before the savings flow
        # was allocated (an over-room one is refused in simulate_year), so it
        # is booked whole; the min() only guards a direct caller.
        ordinary = booked
        for d in deferred:
            if d['role'] != role:
                continue
            slice_ = min(d['amount'], ordinary)
            if slice_ > 0:
                new_ledger.add_contribution(year=ws.year, amount=slice_,
                                            role=role,
                                            claimable_from=d['claimable_from'],
                                            claim_in=d.get('claim_in'))
                ordinary -= slice_
        # Issue #576 review: the RESP slice is never available to the deferred
        # declaration above. It is added after that loop so it is always
        # claimed in the year it is contributed.
        ordinary += resp_extra[role]
        if ordinary > 0:
            new_ledger.add_contribution(year=ws.year, amount=ordinary, role=role)
    ws.new_ledger = new_ledger
    return fired

def _deduction_brackets(ctx: RuleContext) -> list:
    """The combined brackets the RRSP deduction is valued against: this
    year's (``ctx.year_brackets``, DP#20 -- the same brackets the prologue
    taxed the year's income with). A direct ``simulate_year_pure`` caller that
    supplies none gets the start year's loaded brackets for the config's
    province -- real data, resolved, never a zero."""
    if ctx.year_brackets is not None:
        return ctx.year_brackets
    return default_tax_provider().get_combined_brackets(
        ctx.config.start_year, province=ctx.config.province)


def _has_undeducted(ledger, year: int, roles: tuple) -> bool:
    """Whether ``roles`` hold an entry claimable in ``year``. Issue #488: an
    entry whose deduction was deferred past ``year`` does not count."""
    from rrsp_ledger import _is_claimable
    return any(_is_claimable(e, year, roles) for e in ledger)


def _has_scheduled(ledger, year: int, roles: tuple) -> bool:
    """Issue #495: whether ``roles`` hold an undeducted slice scheduled to be
    claimed in ``year``."""
    return any(not e['deducted'] and e['role'] in roles
               and e.get('claim_in') == year for e in ledger)


def _deduction_base(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """The taxable income that the RRSP deduction of ``role``, who still works, is valued and
    capped against this year (issue #286).

    The prologue's taxable income (employment + rental/loan income - s.20(1)(c) interest -
    CCA), read by indexing so a caller that omits it fails with ``KeyError`` (DP#32), plus
    the forced minimum of a LIF (#601), which can land on a salary. A retired adult deducts
    where their income is taxed instead: see ``rrsp_deduction_in_retirement``."""
    from rules_registered_plans import lif_minimum_of, planned_lif_minimums
    return (ctx.allocations[f'_{role}_taxable_income']
            + lif_minimum_of(planned_lif_minimums(ws, ctx), role))


def _retired(ctx: RuleContext, role: str) -> bool:
    return ctx.primary_retired if role == 'primary' else ctx.spouse_retired


@rule('rrsp_deduction')
def apply_rrsp_deduction(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Deduct-now or deduct-later (issue #546: bracket-fill staggering), for each adult who
    still works. What waits at retirement lowers the tax of what they sell (#869).

    Depends on ``rrsp_ledger`` (mutates the same ledger object, which already
    holds this year's contributions as undeducted entries); it reads no
    ``*_rrsp_actual`` amount -- the ledger is the only source of what is
    deductible.

    Issue #286: the deduction is valued with the bracket-fill valuer against
    each contributor's OWN taxable income before the deduction -- primary and
    spousal-RRSP contributions against the primary's
    (``allocations['_primary_taxable_income']``), the spouse's own
    contributions against the spouse's -- and capped at the amount that still
    reduces tax. The excess stays undeducted in the ledger and is claimed in
    later years (``rrsp_deduction_carried_forward``). The base is the TAXABLE
    income the prologue taxed (employment + rental/loan income - s.20(1)(c)
    interest - CCA) plus a LIF minimum (``_deduction_base``), so the
    refund can never exceed the pre-credit tax it reduces. The base is read
    by indexing, and only when that role has
    something to deduct: a caller that omits it gets a ``KeyError``, never a
    deduction silently valued at $0 (DP#32).
    """
    rrsp_deduction_savings = 0.0
    spouse_deduction_savings = 0.0
    deduction_claims = []
    deducted = {'primary': 0.0, 'spouse': 0.0}
    carried_forward = 0.0
    deduct_later_staggered_total = ws.opening_deduct_later_staggered_total
    deduct_later_first_claim_income = ws.opening_deduct_later_first_claim_income
    deduct_later_total_deducted = ws.opening_deduct_later_total_deducted

    brackets = _deduction_brackets(ctx)
    primary_roles = ('primary', 'spousal')
    spouse_roles = ('spouse',)

    # Issue #495: slices whose amount the household fixed for this year are
    # claimed first, whole, whatever the policy below; the policy's own
    # claims are then valued against the income those slices left.
    for roles, role in ((spouse_roles, 'spouse'), (primary_roles, 'primary')):
        if _retired(ctx, role) or not _has_scheduled(ws.new_ledger, ws.year, roles):
            continue
        sched = ws.new_ledger.claim_scheduled(
            year=ws.year, income=_deduction_base(ws, ctx, role),
            brackets=brackets, roles=roles)
        if role == 'spouse':
            spouse_deduction_savings += sched['savings']
        else:
            rrsp_deduction_savings += sched['savings']
        deduction_claims += sched['claims']
        deducted[role] += sched['amount']

    # The spouse's OWN contributions are never staggered (deduct_later is the
    # primary's election): they are claimed now, capped at what still reduces
    # the spouse's tax, on both paths.
    if not _retired(ctx, 'spouse') and _has_undeducted(ws.new_ledger, ws.year, spouse_roles):
        s = ws.new_ledger.claim_useful_deductions(
            year=ws.year, income=_deduction_base(ws, ctx, 'spouse'),
            brackets=brackets, roles=spouse_roles)
        spouse_deduction_savings += s['savings']
        deduction_claims += s['claims']
        deducted['spouse'] += s['amount']
        carried_forward += s['carried_forward']

    if not _retired(ctx, 'primary') and _has_undeducted(ws.new_ledger, ws.year, primary_roles):
        primary_income_this_year = _deduction_base(ws, ctx, 'primary')
        if not ctx.deduct_later or ctx.delay_is_over:
            claim = ws.new_ledger.claim_useful_deductions(
                year=ws.year, income=primary_income_this_year,
                brackets=brackets, roles=primary_roles)
            carried_forward += claim['carried_forward']
        else:
            # Issue #546: stagger the primary/spousal claim toward the bracket
            # target, valuing each year's slice at its bracket-fill marginal
            # rate, until the last year of pay (#869). What stays undeducted
            # here is CHOSEN (the stagger), not a cap, so it is not reported as
            # carried forward.
            claim = ws.new_ledger.claim_deferred_deduction(
                year=ws.year,
                income=primary_income_this_year,
                brackets=brackets,
                bracket_target=ctx.config.deduct_later_bracket_target,
            )
        rrsp_deduction_savings += claim['savings']
        deduction_claims = claim['claims'] + deduction_claims
        deducted['primary'] += claim['amount']
        if ctx.deduct_later and claim['amount'] > 0:
            deduct_later_staggered_total += claim['savings']
            if deduct_later_total_deducted == 0:
                deduct_later_first_claim_income = primary_income_this_year
            deduct_later_total_deducted += claim['amount']

    ws.rrsp_deduction_savings = rrsp_deduction_savings
    ws.spouse_deduction_savings = spouse_deduction_savings
    ws.deduction_claims = deduction_claims
    ws.rrsp_deducted_by_owner = deducted
    ws.rrsp_deduction_carried_forward = carried_forward
    ws.deduct_later_staggered_total = deduct_later_staggered_total
    ws.deduct_later_first_claim_income = deduct_later_first_claim_income
    ws.deduct_later_total_deducted = deduct_later_total_deducted
    ws.deduction_advantage_vs_now = _advantage_of_waiting(ws, brackets)

    # Issue #488: record the income path the best-deduction-schedule report
    # is solved against -- only when the household declared a one-off
    # contribution, so every other run is unchanged. Issue #531: a household
    # that declared a claim schedule on its opening undeducted position needs
    # the same path, because that schedule is reported (and compared) too.
    if ctx.config.registered_contributions or _declares_opening_schedule(
            ctx.config):
        # A retired adult's is filled in by the two rules below, once it's known.
        ws.rrsp_deduction_base = {
            **{role: 0.0 if _retired(ctx, role) else _deduction_base(ws, ctx, role)
               for role in ('primary', 'spouse')},
            'brackets': brackets,
            'delay_is_over': ctx.delay_is_over,
            'not_taxed': {},
        }

    return (rrsp_deduction_savings + spouse_deduction_savings) > 0


def _advantage_of_waiting(ws: YearWorkingState, brackets: list) -> float:
    """Issue #546: what the staggered claims saved in income tax, less what the same total
    would have saved all in the first claim year. A first claim year in retirement already
    deducted all it could, so both sides leave out what it saved, and its income is 0 (#869)."""
    if not ws.deduct_later_total_deducted > 0:
        return 0.0
    from tax_calculator import deduction_value
    return ws.deduct_later_staggered_total - deduction_value(
        ws.deduct_later_first_claim_income, ws.deduct_later_total_deducted, brackets)


def _claim_in_retirement(ws: YearWorkingState, ctx: RuleContext, role: str, amount: float,
                         income_tax: float, oas_kept: float = 0.0) -> None:
    """Record ``amount`` as deducted by ``role``, retired, and what it saved."""
    from rrsp_ledger import DEDUCTED_BY
    ws.deduction_claims = ws.deduction_claims + ws.new_ledger.claim(
        ws.year, amount, income_tax + oas_kept, DEDUCTED_BY[role])
    if role == 'primary' and ctx.deduct_later:
        if ws.opening_deduct_later_total_deducted > 0:
            ws.deduct_later_staggered_total += income_tax
        ws.deduct_later_total_deducted += amount
        ws.deduction_advantage_vs_now = _advantage_of_waiting(ws, _deduction_brackets(ctx))


def _rent_of(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """The taxed rent and loan interest of ``role``, retired. The first adult's is less an older
    loss, and less the part of the interest they deduct that their pensions can't absorb."""
    rent = ctx.allocations[f'_{role}_taxable_income']
    if role == 'primary':
        rent -= (max(0.0, ws.sm_interest_deduction - ws.drawdown_other_taxable_income_primary)
                 + ws.federal_non_capital_loss_deducted)
    return max(0.0, rent)


@rule('rrsp_deduction_in_retirement')
def apply_rrsp_deduction_in_retirement(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #869: a retired adult deducts what still waits from their rent and loan interest.

    The year already taxed that income, so the deduction gives a refund. The interest that
    they deduct, and an older loss, come off the rent first. A sale made earlier in the year
    has used its part. ``BracketTax`` uses the rest on what is sold after this."""
    from rrsp_ledger import lowest_taxed_floor
    from rules_drawdown import income_before_the_withdrawal
    from rules_retirement_income import tax_of_the_year, waiting_deductions
    from tax_calculator import deduction_value
    if ws.rrsp_deduction_base is not None:  # the report's; ``rrsp_deduction_on_sales`` ends it
        ws.rrsp_deduction_base = {**ws.rrsp_deduction_base, **{
            role: _rent_of(ws, ctx, role) for role in ('primary', 'spouse') if _retired(ctx, role)}}
    fired = False
    for role, waiting in waiting_deductions(ws, ctx).items():
        brackets = _deduction_brackets(ctx)
        rent = _rent_of(ws, ctx, role)
        untaxed = lowest_taxed_floor(brackets)
        if rent > 0.0 and untaxed > 0.0:
            raise NotImplementedError(
                f"In {ctx.calendar_year}, income below {untaxed:,.2f} is free of tax. A retired "
                f"adult has rent or loan interest and an RRSP deduction that waits. A property sale "
                f"counts that rent and the other sales don't (#329), so the deduction could be used "
                f"twice.")
        if role in ws.sale_income_by_owner:
            waiting -= tax_of_the_year(ws, ctx).deducted(
                role, income_before_the_withdrawal(ws, ctx, role, 0.0))
        amount = min(waiting, rent)
        if not amount > 0.0:
            continue
        refund = deduction_value(rent, amount, brackets)
        _claim_in_retirement(ws, ctx, role, amount, refund)
        ws.rrsp_refund_on_rent += refund
        ws.rrsp_deducted_by_owner = {**ws.rrsp_deducted_by_owner, role: amount}
        fired = True
    return fired


@rule('rrsp_deduction_on_sales')
def apply_rrsp_deduction_on_sales(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #869: record what the year's withdrawals and sales deducted. It runs after the
    last sale. Each sale already cost less, so this moves no money."""
    if not (_retired(ctx, 'primary') or _retired(ctx, 'spouse')):
        return False
    from dataclasses import replace
    from rrsp_ledger import DEDUCTED_BY, SPLIT_EPSILON
    from rules_drawdown import income_so_far
    from rules_retirement_income import tax_of_the_year, waiting_deductions
    fired = False
    waiting = waiting_deductions(ws, ctx)
    if waiting:
        couple_tax = tax_of_the_year(ws, ctx)
        without = replace(couple_tax, waiting={})
        for role in waiting:
            income = {role: income_so_far(ws, ctx, role)}
            # What the household fixed for this year is claimed whole, used or not (#495).
            amount = max(couple_tax.deducted(role, income[role]),
                         ws.new_ledger.scheduled(ws.year, DEDUCTED_BY[role]))
            if amount > SPLIT_EPSILON:
                saved = [a - b for a, b in zip(without(income)[role], couple_tax(income)[role])]
                _claim_in_retirement(ws, ctx, role, amount, *saved)
                ws.rrsp_tax_saved_on_sales += sum(saved)
                fired = True
        ws.rrsp_deduction_carried_forward += sum(waiting_deductions(ws, ctx).values())
    if ws.rrsp_deduction_base is not None:
        base = {**ws.rrsp_deduction_base, 'not_taxed': {}}
        for role in ('primary', 'spouse'):
            if _retired(ctx, role):
                income = income_so_far(ws, ctx, role)
                base[role] += income.besides_oas
                base['not_taxed'][role] = income.besides_oas - income.sold
        ws.rrsp_deduction_base = base
    return fired


def _declares_opening_schedule(config) -> bool:
    """Whether any adult fixed the split of an opening undeducted RRSP
    position (issue #531), i.e. the schedule report has something to solve."""
    for role in ('primary', 'spouse'):
        member = config.member_by_role(role, {})
        if member.get('rrsp_undeducted_claims'):
            return True
    return False

@rule('fhsa')
def apply_fhsa(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """FHSA contribution (clamped to room and lifetime limit) + growth, and
    this year's annual room addition (issue #124, DP#20). Independent of
    every rule above.

    Issue #912: the FHSA grows at the same per-pot rate machinery the rrsp/tfsa
    pots use (``_blended_pot_rate``) so a declared foreign-equity composition
    drags its return via #641's ``registered_wht_drag`` -- an FHSA has no US-
    treaty exemption, so its foreign holdings leak like a TFSA's. Absent a
    declared fhsa composition (and override/fee) the blended rate IS the flat
    ``ctx.investment_return`` (golden no-op, DP#32).
    """
    from canada_state_accessors import _canada_fhsa_limits, step_further_fhsa_owners

    fhsa_lifetime_remaining = max(0, ws.opening_fhsa_lifetime_limit - ws.opening_fhsa_lifetime_used)
    fhsa_actual = min(ctx.fhsa_contribution, max(0, ws.opening_fhsa_room), fhsa_lifetime_remaining)
    fhsa_pre_growth = ws.opening_fhsa_balance + fhsa_actual
    fhsa_rate = _blended_pot_rate(ctx, 'fhsa', fhsa_pre_growth)
    _record_foreign_withholding_tax(ws, ctx, 'fhsa', fhsa_pre_growth)
    new_fhsa_bal = fhsa_pre_growth * (1 + fhsa_rate)
    new_fhsa_room = max(0, ws.opening_fhsa_room - fhsa_actual)
    new_fhsa_lifetime_used = ws.opening_fhsa_lifetime_used + fhsa_actual

    if ctx.fhsa_annual_limit is not None:
        capped_prior_room = min(new_fhsa_room, _canada_fhsa_limits()[1])
        new_fhsa_room = capped_prior_room + ctx.fhsa_annual_limit

    ws.fhsa_lifetime_remaining = fhsa_lifetime_remaining
    ws.fhsa_actual = fhsa_actual
    # Issue #893: what slot 0 could not absorb is the budget available to the
    # further owners' FHSAs. ctx.fhsa_contribution is sized against what
    # every owner can take (``OwnedAccounts.capacity``, #588).
    ws.fhsa_overflow = max(0.0, ctx.fhsa_contribution - fhsa_actual)
    ws.new_further_fhsa, ws.further_fhsa_actual = step_further_fhsa_owners(
        ws.opening_further_fhsa, contribution=ws.fhsa_overflow,
        growth=ctx.investment_return, annual_limit=ctx.fhsa_annual_limit)
    ws.new_fhsa_bal = new_fhsa_bal
    ws.new_fhsa_room = new_fhsa_room
    ws.new_fhsa_lifetime_used = new_fhsa_lifetime_used
    return fhsa_actual + ws.further_fhsa_actual > 0

@rule('contribution_room')
def apply_contribution_room(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Add this year's annual RRSP/TFSA room (DP#20: year-specific limits
    from the tax data provider). Depends on ``contributions`` for the
    post-contribution room to add onto.

    Issue #674 (ITA s.146(1)): RRSP room accrues on EARNED income, not on
    every taxable dollar -- an Employment Insurance benefit is taxable but
    is NOT earned income, so it must add $0 room. ``simulation.py``'s
    ``_income_components_for_year`` computes ``_primary_earned_income``/
    ``_spouse_earned_income`` (kind-filtered) alongside the taxable
    ``_primary_income``/``_spouse_income`` and every production allocations-
    dict site sets both. The fallback to the taxable total below only fires
    when ``_primary_earned_income`` is truly ABSENT (a caller -- e.g. a unit
    test exercising this rule in isolation -- built an allocations dict that
    never tracked the earned/taxable split at all); an absent key means
    "unknown", not "zero" (DP#32), so it falls back to the pre-#674 taxable-
    income behaviour rather than silently crediting $0 room to a caller that
    was never asked about kinds.
    """
    rrsp_limit = ctx.rrsp_annual_limit if ctx.rrsp_annual_limit is not None else ctx.config.rrsp_annual_max
    tfsa_limit = ctx.tfsa_annual_limit if ctx.tfsa_annual_limit is not None else ctx.config.tfsa_annual_room_per_person
    primary_earned = ctx.allocations.get('_primary_earned_income')
    if primary_earned is None:
        primary_earned = ctx.allocations.get('_primary_income', 130000)
    spouse_earned = ctx.allocations.get('_spouse_earned_income')
    if spouse_earned is None:
        spouse_earned = ctx.allocations.get('_spouse_income', 50000)
    primary_room_added = min(rrsp_limit, ctx.config.rrsp_annual_percent * primary_earned)
    spouse_room_added = min(rrsp_limit, ctx.config.rrsp_annual_percent * spouse_earned)

    ws.new_rrsp_room += primary_room_added
    ws.new_spouse_rrsp_room += spouse_room_added
    ws.new_tfsa_p_room += tfsa_limit
    ws.new_tfsa_sp_room += tfsa_limit
    return (primary_room_added + spouse_room_added + tfsa_limit + tfsa_limit) > 0


def worst_rrsp_refusal(rows) -> Dict:
    """Reduce ranked-scenario ``rrsp_refusal`` summaries (the per-row dicts
    ``summarize_rrsp_refusal`` produces, carried on each ranking row) to the
    ONE summary the run-wide caveat names: the scenario that refused the MOST
    declared money; ties break to the earliest first-refused year. An empty or
    all-clear row set returns the all-clear summary (DP#32: "nothing was
    refused" is a checked result, not an absence).

    Pure function (DP#3); the optimize caller records its result onto
    ``assumptions.rrsp_contribution_refused`` for the fidelity caveat.
    """
    engaged = [r for r in rows
               if isinstance(r, dict) and r.get('engaged')]
    if not engaged:
        return {'engaged': False, 'first_refused_year': None,
                'refused_own_total': 0.0, 'refused_spousal_total': 0.0,
                'refused_spouse_own_total': 0.0}
    return max(
        engaged,
        key=lambda row: (row.get('refused_own_total', 0.0)
                         + row.get('refused_spousal_total', 0.0)
                         + row.get('refused_spouse_own_total', 0.0),
                         -(row.get('first_refused_year')
                           if row.get('first_refused_year') is not None
                           else float('inf'))))


def summarize_rrsp_refusal(results) -> Dict:
    """Fold a trajectory's ``YearResult`` list into the RRSP-refusal facts a
    household needs (issue #170).

    Returns::

        {
          'engaged':              bool,  # any year refused a declared contribution
          'first_refused_year':   int | None,
          'refused_own_total':    float, # sum of own-RRSP refusals across the run
          'refused_spousal_total': float, # sum of spousal-RRSP refusals
          'refused_spouse_own_total': float, # sum of spouse's OWN-RRSP refusals (#176)
        }

    Mirrors ``decumulation.summarize_drawdown_shortfall`` (#707): the facts are
    folded once from the trajectory and travel as DATA, so the model_fidelity
    caveat (which reads ``assumptions.rrsp_contribution_refused`` off the cfg)
    can surface them on every output surface without recomputing (DP#9/DP#3).
    """
    engaged = False
    first_year = None
    own_total = 0.0
    spousal_total = 0.0
    spouse_own_total = 0.0
    for r in results:
        own = getattr(r, 'rrsp_contribution_refused_own', 0.0)
        spousal = getattr(r, 'rrsp_contribution_refused_spousal', 0.0)
        spouse_own = getattr(r, 'rrsp_contribution_refused_spouse_own', 0.0)
        if own > 0 or spousal > 0 or spouse_own > 0:
            engaged = True
            if first_year is None:
                first_year = getattr(r, 'year', None)
        own_total += own
        spousal_total += spousal
        spouse_own_total += spouse_own
    return {
        'engaged': engaged,
        'first_refused_year': first_year,
        'refused_own_total': own_total,
        'refused_spousal_total': spousal_total,
        'refused_spouse_own_total': spouse_own_total,
    }


def summarize_rrsp_deduction_carry_forward(results) -> Dict:
    """Fold a trajectory's ``YearResult`` list into the RRSP carry-forward
    facts (issue #286): whether any year's contributions exceeded the
    deduction still useful against that year's taxable income, so the excess
    stayed undeducted in the ledger for a later year.

    Returns::

        {
          'engaged':                bool,   # some year carried an excess, or some is left
          'first_carried_year':     int | None,
          'first_carried_amount':   float,  # carried at the end of that year
          'max_carried_forward':    float,  # largest year-end carry
          'carried_at_horizon_end': float,  # still undeducted after the last year
        }

    Same shape and bridge as ``summarize_rrsp_refusal`` (#170): folded once
    from the trajectory, carried on the ranking row, and recorded onto
    ``assumptions.rrsp_deduction_carried_forward`` for the fidelity caveat.
    """
    engaged = False
    first_year = None
    first_amount = 0.0
    max_carried = 0.0
    for r in results:
        carried = r.rrsp_deduction_carried_forward
        if carried > 0:
            if not engaged:
                engaged = True
                first_year = r.year
                first_amount = carried
            max_carried = max(max_carried, carried)
    # Issue #869: at the end, what was delayed on purpose counts too.
    last = sum(results[-1].rrsp_undeducted_by_owner.values()) if results else 0.0
    return {
        'engaged': engaged or last > 0.005,
        'first_carried_year': first_year,
        'first_carried_amount': first_amount,
        'max_carried_forward': max_carried,
        'carried_at_horizon_end': last,
    }


def worst_rrsp_deduction_carry_forward(rows) -> Dict:
    """Reduce ranked-scenario carry-forward summaries to the one that the
    run-wide caveat names: the scenario that carried the most (ties break to the
    earliest first-carried year), with the most that any scenario still had
    waiting at the end (#869). An empty or all-clear row set returns the
    all-clear summary (a checked result, not an absence -- DP#32)."""
    engaged = [r for r in rows if isinstance(r, dict) and r.get('engaged')]
    if not engaged:
        return {'engaged': False, 'first_carried_year': None,
                'first_carried_amount': 0.0, 'max_carried_forward': 0.0,
                'carried_at_horizon_end': 0.0}
    most = max(
        engaged,
        key=lambda row: (row['max_carried_forward'],
                         -(row['first_carried_year']
                           if row['first_carried_year'] is not None
                           else float('inf'))))
    return {**most, 'carried_at_horizon_end': max(r['carried_at_horizon_end'] for r in engaged)}
