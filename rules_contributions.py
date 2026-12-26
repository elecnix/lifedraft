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

from typing import Dict, NamedTuple, Optional

from rrsp_ledger import _is_claimable, current_bracket_floor, lowest_taxed_floor
from rule_registry import RuleContext, YearWorkingState, rule
from rules_growth import _blended_pot_rate, _record_foreign_withholding_tax
from tax_calculator import deduction_value, useful_brackets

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
    supplies none gets the same year's from the household's tax schedule."""
    if ctx.year_brackets is not None:
        return ctx.year_brackets
    return ctx.config.tax_schedule.brackets(ctx.config.start_year + ctx.year)


#: The ledger roles whose deductions each adult claims.
_LEDGER_ROLES = {'primary': ('primary', 'spousal'), 'spouse': ('spouse',)}


class _Waiting(NamedTuple):
    """What an adult has not deducted yet at the start of the year's claims."""
    total: float
    #: Issue #495: the slices scheduled to be claimed this year. None when there are none.
    scheduled: Optional[float]
    #: What may be claimed freely this year. Issue #488: an entry whose deduction was deferred
    #: past this year does not count. None when there is none.
    claimable: Optional[float]


def _what_waits(ledger, year: int) -> Dict[str, _Waiting]:
    """One reading of the ledger, which holds every contribution since the first year."""
    undeducted = [e for e in ledger if not e['deducted']]
    waiting = {}
    for role, roles in _LEDGER_ROLES.items():
        own = [e for e in undeducted if e['role'] in roles]
        scheduled = [e['amount'] for e in own if e.get('claim_in') == year]
        claimable = [e['amount'] for e in own if _is_claimable(e, year, roles)]
        waiting[role] = _Waiting(sum(e['amount'] for e in own),
                                 sum(scheduled) if scheduled else None,
                                 sum(claimable) if claimable else None)
    return waiting


def _filed_year(ws: YearWorkingState, ctx: RuleContext):
    """The return of the year's workers, on the income of ``_deduction_base``. None when nobody
    works, and for a direct ``simulate_year_pure`` caller, who gives taxable incomes only."""
    filed = ctx.allocations.get('_filed_year')
    if filed is None:
        return None
    from rules_registered_plans import lif_minimum_of, planned_lif_minimums
    minimums = planned_lif_minimums(ws, ctx)
    return filed.with_lif({role: lif_minimum_of(minimums, role) for role in filed.incomes})


def _claim_order(filed, bases: Dict, waiting: Dict) -> tuple:
    """Who claims first: of two workers, the one with the lower income, which is the net income
    of their return before any RRSP deduction. When they are equal, it's the younger one, then
    the one with less to deduct. It depends on the people and not on their place in the
    document. The order changes the claims only when the two share Quebec's age and
    retirement credit."""
    if filed is None or len(filed.incomes) < 2 or None in bases.values():
        return 'spouse', 'primary'
    return tuple(sorted(bases, key=lambda role: (
        bases[role], filed.tax_return.adults[role].age, waiting[role])))


def _deduction_prices(ctx: RuleContext, filed, role: str, base: float, deducted: Dict,
                      most: float) -> list:
    """What each dollar deducted from ``base`` saves, as brackets. A worker's come from their
    return, so the basic amounts count (#325). A retired adult keeps the year's brackets until
    their return holds their pension (#329)."""
    if filed is None or role not in filed.incomes:
        return _deduction_brackets(ctx)
    return filed.scale(role, base, deducted, most)


def _deduction_base(ws: YearWorkingState, ctx: RuleContext, role: str) -> float:
    """The taxable income ``role``'s RRSP deduction is valued and capped
    against this year (issue #286).

    The prologue's taxable income (employment + rental/loan income -
    s.20(1)(c) interest - CCA), read by indexing so a caller that omits it
    fails with ``KeyError`` (DP#32) -- PLUS, once the member is retired, the
    retirement income the ``retirement_income`` rule (which runs first) has
    already determined for them: their own CPP + pension + OAS (the
    OAS-inclusive ``drawdown_bracket_fill_base_*``) and their FORCED RRIF
    minimum (opening RRSP balance x the age factor). The prologue zeroes a
    retiree's employment income, so without this a deduction still carried at
    retirement -- or a spousal-RRSP contribution made after it -- would never
    be claimed, contradicting ITA s.146(5)'s carry-forward. The discretionary
    drawdown is sized later in the fold and is NOT in this base, so the
    deduction is valued against a floor of the retiree's taxable income (an
    understatement, never an over-refund).
    """
    base = ctx.allocations[f'_{role}_taxable_income']
    # Issue #601: the LIF minimum is its owner's taxable income too.
    from rules_registered_plans import lif_minimum_of, planned_lif_minimums
    base += lif_minimum_of(planned_lif_minimums(ws, ctx), role)
    if ws.any_retired:
        if role == 'primary':
            base += (ws.drawdown_bracket_fill_base_primary
                     + ws.opening_rrsp_balance * ws.rrif_min_rate_primary)
        else:
            base += (ws.drawdown_bracket_fill_base_spouse
                     + (ws.opening_spouse_rrsp_balance
                        + ws.opening_spousal_rrsp_balance)
                     * ws.rrif_min_rate_spouse)
    return base


@rule('rrsp_deduction')
def apply_rrsp_deduction(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Deduct-now or deduct-later (issue #546: bracket-fill staggering).
    Depends on ``rrsp_ledger`` (mutates the same ledger object, which already
    holds this year's contributions as undeducted entries); it reads no
    ``*_rrsp_actual`` amount -- the ledger is the only source of what is
    deductible.

    Issue #325: a worker's deduction is priced with their own return, and a
    dollar is useful while it lowers the tax of the two adults together.

    Issue #286: the deduction is valued with the bracket-fill valuer against
    each contributor's OWN taxable income before the deduction -- primary and
    spousal-RRSP contributions against the primary's
    (``allocations['_primary_taxable_income']``), the spouse's own
    contributions against the spouse's -- and capped at the amount that still
    reduces tax. The excess stays undeducted in the ledger and is claimed in
    later years (``rrsp_deduction_carried_forward``). The base is the TAXABLE
    income the prologue taxed (employment + rental/loan income - s.20(1)(c)
    interest - CCA) plus, for a retired member, the CPP/pension/OAS and forced
    RRIF minimum already known this year (``_deduction_base``), so a carry
    still open at retirement is claimed against retirement income and the
    refund can never exceed the pre-credit tax it reduces. The base is read
    by indexing, and only when that role has
    something to deduct: a caller that omits it gets a ``KeyError``, never a
    deduction silently valued at $0 (DP#32).
    """
    deducted = {'primary': 0.0, 'spouse': 0.0}
    carried_forward = 0.0
    deduct_later_staggered_total = ws.opening_deduct_later_staggered_total
    deduct_later_first_claim_income = ws.opening_deduct_later_first_claim_income
    deduct_later_first_claim_brackets = ws.opening_deduct_later_first_claim_brackets
    deduct_later_total_deducted = ws.opening_deduct_later_total_deducted

    ledger = ws.new_ledger
    waiting = _what_waits(ledger, ws.year)
    bases = {role: None if (own.scheduled, own.claimable) == (None, None)
             else _deduction_base(ws, ctx, role) for role, own in waiting.items()}
    filed = _filed_year(ws, ctx)
    savings = {'primary': 0.0, 'spouse': 0.0}
    scheduled_claims, chosen_claims = [], {'primary': [], 'spouse': []}

    def prices(role, most):
        return _deduction_prices(ctx, filed, role, bases[role], deducted, most)

    # In Quebec, one adult's deduction can change what the other's is worth, so the second one
    # is priced on what the first claim left.
    order = _claim_order(filed, bases, {role: own.total for role, own in waiting.items()})
    for role in order:
        roles = _LEDGER_ROLES[role]
        # Issue #495: slices whose amount the household fixed for this year are
        # claimed first, whole, whatever the policy below; the policy's own
        # claims are then valued against the income those slices left.
        _, scheduled, claimable = waiting[role]
        if scheduled is not None:
            claim = ledger.claim_scheduled(
                year=ws.year, income=bases[role], brackets=prices(role, scheduled), roles=roles)
            savings[role] += claim['savings']
            scheduled_claims += claim['claims']
            deducted[role] += claim['amount']

        if claimable is None:
            continue
        left = bases[role] - deducted[role]
        # The spouse's OWN contributions are never staggered (deduct_later is the
        # primary's election): they are claimed now, capped at what still reduces
        # the tax, on both paths.
        if role == 'spouse' or not ctx.deduct_later:
            claim = ledger.claim_useful_deductions(
                year=ws.year, income=bases[role],
                brackets=useful_brackets(left, prices(role, claimable)), roles=roles)
            carried_forward += claim['carried_forward']
        else:
            # Issue #546: stagger the primary/spousal claim toward the bracket
            # target, valuing each year's slice at its bracket-fill marginal
            # rate. What stays undeducted here is CHOSEN (the stagger), not a
            # cap, so it is not reported as carried forward.
            brackets, target = prices(role, claimable), ctx.config.deduct_later_bracket_target
            if filed is not None and role in filed.incomes:
                # Without a declared target, the claim stops at the bottom of the legal
                # bracket that the income is in. Neither goes past the last useful dollar.
                target = max(
                    target if target > 0
                    else current_bracket_floor(bases[role], _deduction_brackets(ctx)),
                    lowest_taxed_floor(useful_brackets(left, brackets)))
            if deduct_later_total_deducted == 0:
                first_claim_brackets = prices(role, max(0.0, left))
            claim = ledger.claim_deferred_deduction(
                year=ws.year, income=bases[role], brackets=brackets, bracket_target=target)
            if claim['amount'] > 0:
                deduct_later_staggered_total += claim['savings']
                if deduct_later_total_deducted == 0:
                    deduct_later_first_claim_income = left
                    deduct_later_first_claim_brackets = first_claim_brackets
                deduct_later_total_deducted += claim['amount']
        savings[role] += claim['savings']
        chosen_claims[role] = claim['claims']
        deducted[role] += claim['amount']

    rrsp_deduction_savings, spouse_deduction_savings = savings['primary'], savings['spouse']
    deduction_claims = chosen_claims['primary'] + scheduled_claims + chosen_claims['spouse']

    # Issue #546: staggered bracket-fill total minus the bracket-fill value
    # of deducting the same total all in the first claim year.
    if deduct_later_total_deducted > 0:
        lump_now_total = deduction_value(
            deduct_later_first_claim_income, deduct_later_total_deducted,
            deduct_later_first_claim_brackets)
        deduction_advantage_vs_now = deduct_later_staggered_total - lump_now_total
    else:
        deduction_advantage_vs_now = 0.0

    ws.rrsp_deduction_savings = rrsp_deduction_savings
    ws.spouse_deduction_savings = spouse_deduction_savings
    ws.deduction_claims = deduction_claims
    ws.rrsp_deducted_by_owner = deducted
    ws.tax_lowered_by_deduction = savings if filed is None or not any(deducted.values()) else {
        **savings, **filed.lowered_by(deducted)}
    ws.rrsp_deduction_carried_forward = carried_forward
    ws.deduct_later_staggered_total = deduct_later_staggered_total
    ws.deduct_later_first_claim_income = deduct_later_first_claim_income
    ws.deduct_later_first_claim_brackets = deduct_later_first_claim_brackets
    ws.deduct_later_total_deducted = deduct_later_total_deducted
    ws.deduction_advantage_vs_now = deduction_advantage_vs_now

    # Issue #488: record the income path the best-deduction-schedule report
    # is solved against -- only when the household declared a one-off
    # contribution, so every other run is unchanged. Issue #531: a household
    # that declared a claim schedule on its opening undeducted position needs
    # the same path, because that schedule is reported (and compared) too.
    if ctx.config.registered_contributions or _declares_opening_schedule(
            ctx.config):
        # As above, the first to claim is priced without what the other one deducts.
        base = {role: _deduction_base(ws, ctx, role) for role in _LEDGER_ROLES}
        before = {order[0]: {}, order[1]: {order[0]: deducted[order[0]]}}
        ws.rrsp_deduction_base = {
            **base,
            'brackets': {
                role: _deduction_prices(ctx, filed, role, base[role], before[role], base[role])
                for role in _LEDGER_ROLES},
        }

    return (rrsp_deduction_savings + spouse_deduction_savings) > 0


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
          'engaged':                bool,   # some year carried an excess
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
    last = 0.0
    for r in results:
        carried = r.rrsp_deduction_carried_forward
        if carried > 0:
            if not engaged:
                engaged = True
                first_year = r.year
                first_amount = carried
            max_carried = max(max_carried, carried)
        last = carried
    return {
        'engaged': engaged,
        'first_carried_year': first_year,
        'first_carried_amount': first_amount,
        'max_carried_forward': max_carried,
        'carried_at_horizon_end': last,
    }


def worst_rrsp_deduction_carry_forward(rows) -> Dict:
    """Reduce ranked-scenario carry-forward summaries to the ONE the run-wide
    caveat names: the scenario that carried the most (ties break to the
    earliest first-carried year). An empty or all-clear row set returns the
    all-clear summary (a checked result, not an absence -- DP#32)."""
    engaged = [r for r in rows if isinstance(r, dict) and r.get('engaged')]
    if not engaged:
        return {'engaged': False, 'first_carried_year': None,
                'first_carried_amount': 0.0, 'max_carried_forward': 0.0,
                'carried_at_horizon_end': 0.0}
    return max(
        engaged,
        key=lambda row: (row['max_carried_forward'],
                         -(row['first_carried_year']
                           if row['first_carried_year'] is not None
                           else float('inf'))))
