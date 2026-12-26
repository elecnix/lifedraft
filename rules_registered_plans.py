"""Registered-plan program rules with their own statutory machinery.

``lira_lif`` (locked-in transfer + the LIF minimum/maximum schedule) and
``resp`` (contributions, CESG/QESI grants, EAP wind-down, plan collapse).
Both are government programs with their own eligibility calendar and their own
lifetime caps -- DP#10 -- rather than plain compounding, which is why they sit
here and not in ``rules_growth``.

Split out of ``simulation_rules.py``; the rule bodies are unchanged.
"""

from __future__ import annotations

from typing import Dict, List

from rule_registry import RuleContext, YearWorkingState, rule
from rules_growth import _blended_pot_rate, _record_foreign_withholding_tax


# The household's LIF is stored under its owner's id when one adult owns it, but
# no rule reads that id yet: until a later step of #602, its forced minimum is
# the first adult's, and everything below takes that as given. Two older places assume the same owner, for a
# discretionary draw (retirement_transition._KEY_OWNER) and for the tax at death
# (objective.py), so #602 has to change all three.
_LIF_OWNER = 'primary'


def _lif_minimum_and_maximum(fund, calendar_year: int) -> tuple:
    """One LIF's forced minimum, held to its statutory maximum, and that maximum."""
    minimum = fund.minimum_withdrawal(calendar_year)
    maximum = fund.maximum_withdrawal(calendar_year)
    if minimum > maximum and maximum > 0:
        minimum = maximum
    return minimum, maximum


def planned_lif_minimums(ws: YearWorkingState, ctx: RuleContext) -> dict:
    """What ``apply_lira_lif`` will force out this year, by owner.

    A rule that runs before it needs the figure (#601): deductions are valued
    knowing that this taxable cash arrives. It reads only
    opening balances. Empty in a year with no open LIF, including the conversion
    year, which takes no minimum.
    """
    planned = {}
    if (ws.opening_lif_balance > 0 and ws.opening_lif_birth_year > 0
            and not ws.opening_lira_balance > 0):
        from canada_state_accessors import _get_lif_conversion_provider
        fund = _get_lif_conversion_provider().make_lif_fund(
            balance=ws.opening_lif_balance,
            owner_birth_year=ws.opening_lif_birth_year,
            reference_rate=ws.opening_lif_reference_rate,
            jurisdiction=ws.opening_lif_jurisdiction,
        )
        planned[_LIF_OWNER], _ = _lif_minimum_and_maximum(fund, ctx.calendar_year)
    return planned


def lif_minimum_of(minimums: dict, role: str) -> float:
    """What ``role``'s LIF forces out. A member with no LIF owes no minimum."""
    return minimums[role] if role in minimums else 0.0


def working_income_under_lif(ctx: RuleContext, role: str, lif_minimum: float) -> float:
    """Income of a member who still works, that a LIF minimum is taxed on top of.

    A LIF can open before retirement, so its minimum can land on a salary. The
    retirement bases hold only pensions, which is why a RRIF, never forced on a
    working member, does not need this.
    """
    retired = ctx.primary_retired if role == 'primary' else ctx.spouse_retired
    if retired or not lif_minimum > 0:
        return 0.0
    return ctx.allocations[f'_{role}_taxable_income']


@rule('lira_lif')
def apply_lira_lif(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """CRI/LIRA growth + conversion to LIF at the statutory age, and LIF
    mandatory min/max withdrawals once converted (issue #230/#343).
    Independent of every other rule this year (locked-in accounts are not
    touched by contributions/deductions); must run before ``resp`` only
    because that is this file's declared narrative order, not a real
    dependency -- kept immediately after growth per the original engine's
    section order (DP#26: preserving relative order keeps the refactor
    byte-identical to what it replaces).

    Issue #912: the LIRA and LIF grow at the same per-pot rate machinery the
    rrsp/tfsa pots use (``_blended_pot_rate``) so a declared foreign-equity
    composition drags their return via #641's ``registered_wht_drag`` -- LIRA/
    LIF are locked-in RETIREMENT accounts, so their foreign holdings carry the
    RRSP US-treaty exemption (leak like an RRSP's). Absent a declared lira/lif
    composition (and override/fee) the blended rate IS the flat
    ``ctx.investment_return`` (golden no-op, DP#32).

    Issue #671: both are one locked-in pot, so what the household declared on
    the account keeps applying after the conversion, under the same ``lira`` key.
    The money stays invested in the conversion year, so it earns that year's
    return once, like any other year.
    """
    from canada_state_accessors import _get_lif_conversion_provider

    lif_withdrawal = 0.0
    new_lira_balance = ws.opening_lira_balance
    new_lif_balance = ws.opening_lif_balance
    new_lif_birth_year = ws.opening_lif_birth_year
    new_lif_jurisdiction = ws.opening_lif_jurisdiction
    new_lif_reference_rate = ws.opening_lif_reference_rate

    fired = False
    lif_provider = None
    if ((ws.opening_lira_balance > 0 and ws.opening_lira_birth_year > 0)
            or (ws.opening_lif_balance > 0 and ws.opening_lif_birth_year > 0)):
        lif_provider = _get_lif_conversion_provider()

    # Issue #1002: the LIF statutory MAXIMUM withdrawal for the year, computed
    # on the same fund the forced-minimum path builds (opening balance for an
    # existing LIF, the just-converted balance in a LIRA->LIF conversion year).
    # Stays 0.0 when there is no LIF activity this year. Stored on ws so the
    # discretionary drawdown (apply_retirement_drawdown, later in the fold) can
    # cap the discretionary LIF draw at ``max - lif_withdrawal`` -- preventing
    # the total (forced min + discretionary) from exceeding the annual ceiling
    # the forced path already enforces on its own slice.
    lif_maximum_withdrawal = 0.0

    if ws.opening_lira_balance > 0 and ws.opening_lira_birth_year > 0:
        # Issue #343: compare against the absolute calendar year, not the
        # 0-based projection index.
        # Issue #708: the conversion year is event-driven — the EARLIER of an
        # elected conversion date (lira.conversion_date) and the mandatory
        # age-71 backstop. An absent election (opening_lira_conversion_year
        # == 0) yields the backstop, byte-identical to the pre-#708 path. The
        # jurisdiction's earliest-permitted conversion age is enforced inside
        # the provider (Quebec: no minimum, sourced; federal/Ontario: rejected
        # rather than guessed).
        election_year = ws.opening_lira_conversion_year
        convert_year = lif_provider.lif_conversion_year(
            ws.opening_lira_birth_year,
            ws.opening_lira_jurisdiction,
            election_year if election_year > 0 else None,
        )
        if ctx.calendar_year >= convert_year:
            account = lif_provider.make_locked_in_account(
                balance=ws.opening_lira_balance,
                birth_year=ws.opening_lira_birth_year,
                jurisdiction=ws.opening_lira_jurisdiction,
            )
            lif_fund, depleted_account = account.convert_to_lif(
                ctx.calendar_year, reference_rate=ws.opening_lira_reference_rate)
            new_lira_balance = 0.0
            lif_rate = _blended_pot_rate(ctx, 'lira', lif_fund.balance)
            _record_foreign_withholding_tax(ws, ctx, 'lira', lif_fund.balance)
            new_lif_balance = lif_fund.balance * (1 + lif_rate)
            new_lif_birth_year = lif_fund.owner_birth_year
            new_lif_jurisdiction = lif_fund.jurisdiction
            new_lif_reference_rate = lif_fund.reference_rate
            # Issue #1002: the freshly-converted LIF is a live account this
            # year -- record its statutory maximum so a discretionary draw
            # ordered against it (drawdown_order front-loads 'lif') is capped
            # rather than over-drawing. No forced minimum is taken in the
            # conversion year (the block below is gated on opening_lif_balance
            # > 0, which is 0 here), so the whole ceiling is discretionary room.
            lif_maximum_withdrawal = lif_fund.maximum_withdrawal(ctx.calendar_year)
            fired = True
        else:
            lira_rate = _blended_pot_rate(ctx, 'lira', ws.opening_lira_balance)
            _record_foreign_withholding_tax(
                ws, ctx, 'lira', ws.opening_lira_balance)
            new_lira_balance = ws.opening_lira_balance * (1 + lira_rate)
            fired = True

    if ws.opening_lif_balance > 0 and ws.opening_lif_birth_year > 0 and new_lira_balance == 0:
        fund = lif_provider.make_lif_fund(
            balance=new_lif_balance if new_lif_balance > 0 else ws.opening_lif_balance,
            owner_birth_year=ws.opening_lif_birth_year,
            reference_rate=ws.opening_lif_reference_rate,
            jurisdiction=ws.opening_lif_jurisdiction,
        )
        lif_withdrawal, max_withdrawal = _lif_minimum_and_maximum(
            fund, ctx.calendar_year)
        # Issue #1002: record the statutory maximum (on the opening fund) so the
        # discretionary drawdown caps the residual at ``max - lif_withdrawal``.
        lif_maximum_withdrawal = max_withdrawal
        actual_withdrawal, updated_fund = fund.withdraw(lif_withdrawal, ctx.calendar_year)
        lif_rate = _blended_pot_rate(ctx, 'lira', updated_fund.balance)
        _record_foreign_withholding_tax(ws, ctx, 'lira', updated_fund.balance)
        _, grown_fund = updated_fund.grow(lif_rate)
        new_lif_balance = grown_fund.balance
        new_lif_birth_year = grown_fund.owner_birth_year
        new_lif_jurisdiction = grown_fund.jurisdiction
        new_lif_reference_rate = grown_fund.reference_rate
        fired = True
    elif ws.opening_lif_balance > 0 and ws.opening_lira_balance > 0:
        # Defensive: LIF exists but LIRA hasn't converted yet.
        lif_rate = _blended_pot_rate(ctx, 'lira', ws.opening_lif_balance)
        _record_foreign_withholding_tax(
            ws, ctx, 'lira', ws.opening_lif_balance)
        new_lif_balance = ws.opening_lif_balance * (1 + lif_rate)
        fired = True

    ws.lif_withdrawal = lif_withdrawal
    ws.forced_lif_by_owner = {_LIF_OWNER: lif_withdrawal}
    ws.lif_maximum_withdrawal = lif_maximum_withdrawal
    ws.new_lira_balance = new_lira_balance
    ws.new_lif_balance = new_lif_balance
    ws.new_lif_birth_year = new_lif_birth_year
    ws.new_lif_jurisdiction = new_lif_jurisdiction
    ws.new_lif_reference_rate = new_lif_reference_rate
    return fired

def _reinvest_study_withdrawals(ws: YearWorkingState, ctx: RuleContext,
                                amount: float) -> None:
    """Put a study year's EAP/PSE proceeds through the #569 fill rule.

    The RESP rule is the second caller of ``allocate_withdrawn_money`` -- the
    SAME helper the year-0 ``resp_action``/free-cash path uses -- so a
    withdrawal-for-school path and a transfer/collapse path are measured on
    one surface. Room is read from the post-contribution working state and
    written back there, which is why this rule runs before ``rrsp_ledger`` /
    ``rrsp_deduction``: an RRSP slice must enter the same ledger and be
    deductible in the year it is contributed.

    No FHSA/RESP room is offered here: the annual FHSA contribution has not
    been placed yet, and a study-year withdrawal must not silently refill the
    RESP it is draining. The remaining waterfall (TFSA -> RRSP -> non-reg) is
    unchanged. Every dollar is accounted for or the run fails (DP#32).
    """
    from strategy import FamilyState, StrategyEngine, allocate_withdrawn_money

    if ctx.strategy is None:
        raise ValueError(
            "a study-year RESP withdrawal needs the declared allocation "
            "strategy to reinvest its EAP/PSE proceeds (#576); "
            "simulate_year_pure received strategy=None")

    family_state = FamilyState(
        primary_income=ctx.allocations.get('_primary_income', 0.0),
        spouse_income=ctx.allocations.get('_spouse_income', 0.0),
        primary_marginal_rate=ctx.primary_marginal_rate,
        spouse_marginal_rate=ctx.spouse_marginal_rate,
        primary_rrsp_room=ws.new_rrsp_room,
        spouse_rrsp_room=ws.new_spouse_rrsp_room,
        primary_tfsa_room=ws.new_tfsa_p_room,
        spouse_tfsa_room=ws.new_tfsa_sp_room,
        fhsa_room=0.0,
        fhsa_lifetime_remaining=0.0,
        resp_eligible_children=0,
        resp_contribution_capacity=0.0,
        annual_savings=0.0,
        bracket_gap=ctx.primary_marginal_rate - ctx.spouse_marginal_rate,
    )
    allocation, _ = allocate_withdrawn_money(
        StrategyEngine(ctx.strategy), family_state, amount)
    if abs(allocation.total_allocated - amount) > 1e-6:
        raise RuntimeError(
            "the #569 room-filling rule left part of a study-year RESP "
            f"withdrawal unallocated ({allocation.total_allocated!r} of "
            f"{amount!r}); refusing to drop the difference (#576, DP#32)")

    # Book the destination in the RESP audit map; the ledger and deduction
    # rules (which run immediately after this rule) fold the RRSP/RRSP-spousal
    # slices in, and the year-result/solvency seams read the whole map. The
    # existing contribution fields are left to the `contributions` rule -- a
    # second writer here would make their producer/consumer order ambiguous.
    # Put the dollars on the balance sheet; ACB moves with a non-registered
    # contribution (DP#19).
    ws.new_rrsp_bal += allocation.primary_rrsp
    ws.new_spousal_rrsp_bal += allocation.spousal_rrsp
    ws.new_spouse_rrsp_bal += allocation.spouse_rrsp
    ws.new_tfsa_p_bal += allocation.primary_tfsa
    ws.new_tfsa_sp_bal += allocation.spouse_tfsa
    ws.new_nonreg_bal += allocation.non_reg
    ws.new_nonreg_acb += allocation.non_reg
    ws.new_rrsp_room = max(
        0.0, ws.new_rrsp_room - allocation.primary_rrsp
        - allocation.spousal_rrsp)
    ws.new_spouse_rrsp_room = max(
        0.0, ws.new_spouse_rrsp_room - allocation.spouse_rrsp)
    ws.new_tfsa_p_room = max(0.0, ws.new_tfsa_p_room - allocation.primary_tfsa)
    ws.new_tfsa_sp_room = max(0.0, ws.new_tfsa_sp_room - allocation.spouse_tfsa)
    ws.resp_reinvestment = {
        'primary_rrsp': allocation.primary_rrsp,
        'spousal_rrsp': allocation.spousal_rrsp,
        'spouse_rrsp': allocation.spouse_rrsp,
        'primary_tfsa': allocation.primary_tfsa,
        'spouse_tfsa': allocation.spouse_tfsa,
        'non_reg': allocation.non_reg,
    }


def _more_than_a_cent(amount: float) -> float:
    """``amount``, or 0.0 when it is only what rounding left behind."""
    return amount if amount >= 0.01 else 0.0


@rule('resp')
def apply_resp(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """RESP: contribute, grow, then wind down as EAP/PSE across the study
    window, or collapse via AIP once the window closes with money left
    over (issue #578, DP#1/DP#28: eligibility is date-computed from
    birth_year). Depends on ``contributions`` only via ``ctx.resp_data``
    (pre-computed CESG/QESI grants), not on any other rule's ``ws`` output.
    """
    from countries.canada.resp_rules import (
        RESPCalculator,
        resp_study_window_for_child,
        resp_annual_withdrawal, resp_collapse_aip, resp_parts_held,
        eap_payment_limit, eap_limited_years,
        assert_eap_within_limit,
    )

    resp_balances = ws.opening_resp_balances
    resp_contributions = ws.opening_resp_contributions
    resp_cesg = ws.opening_resp_cesg
    resp_qesi = ws.opening_resp_qesi
    n_resp_children = len(resp_balances)
    new_resp_balances = []
    new_resp_contributions = []
    new_resp_cesg = []
    new_resp_qesi = []
    resp_eap_paid = 0.0
    resp_pse_paid = 0.0
    resp_study_proceeds = 0.0
    resp_aip_tax = 0.0
    resp_aip_rrsp_transfer = 0.0
    contributions_lost = 0.0
    grants_lost = 0.0
    fired = False

    for i in range(n_resp_children):
        bal = resp_balances[i]
        contrib_i = resp_contributions[i] if i < len(resp_contributions) else 0.0
        cesg_i = resp_cesg[i] if i < len(resp_cesg) else 0.0
        qesi_i = resp_qesi[i] if i < len(resp_qesi) else 0.0

        if ctx.resp_data and i < len(ctx.resp_data):
            ch_contrib = ctx.resp_data[i].get('contribution', 0)
            ch_cesg = ctx.resp_data[i].get('cesg', 0)
            ch_qesi = ctx.resp_data[i].get('qesi', 0)
        elif not ctx.resp_data:
            ch_contrib = ws.resp_alloc / n_resp_children
            ch_cesg = 0.0
            ch_qesi = 0.0
        else:
            ch_contrib = ch_cesg = ch_qesi = 0.0

        if ch_contrib or ch_cesg or ch_qesi:
            fired = True

        bal = (bal + ch_contrib + ch_cesg + ch_qesi) * (1 + ctx.investment_return)
        contrib_i += ch_contrib
        cesg_i += ch_cesg
        qesi_i += ch_qesi
        # Issue #887: contrib_i, cesg_i and qesi_i record what was paid in. A plan that
        # lost money pays only what it holds. The record stays, so a plan that recovers
        # still gives its contributions back tax-free.
        held = resp_parts_held(bal, contrib_i, cesg_i, qesi_i)
        wound_down = False

        birth_year = ctx.config.children[i].get('birth_year', 0) if i < len(ctx.config.children) else 0
        if not birth_year and i < len(ctx.config.children):
            age = ctx.config.children[i].get('age', 0)
            birth_year = (ctx.config.start_year - age) if age else 0

        if birth_year > 0:
            # Issue #714: THIS child's declared study window (people[].
            # study_periods[] -> child['study_periods']) when they gave one,
            # and only otherwise the household-wide age assumption. Before
            # this, study_periods was mapped and read by nobody, so every
            # beneficiary wound down on the GLOBAL assumptions.resp.
            # study_start_age regardless of when they actually study.
            #
            # Computed ONCE and used by all three predicates below. It used to
            # be derived here and then independently re-derived inside
            # is_resp_study_year()/has_aged_out_of_resp_study() from the same
            # inputs -- three spellings of one window, which is how a per-child
            # window could be added to the config and silently disagree with
            # the one the withdrawal maths actually used (DP#9).
            child_cfg = ctx.config.children[i] if i < len(ctx.config.children) else {}
            first_year, last_year = resp_study_window_for_child(
                child_cfg, birth_year,
                ctx.config.resp_study_start_age, ctx.config.resp_study_duration_years)
            in_study_year = first_year <= ctx.calendar_year <= last_year
            has_aged_out = ctx.calendar_year > last_year

            if ctx.config.resp_used_for_education and in_study_year:
                years_left = last_year - ctx.calendar_year + 1
                # Issue #276: ITA s.146.1(2)(g.1) caps a full-time student's
                # EAPs until they have been enrolled for 13 consecutive weeks,
                # i.e. in the first year of the window and of a restart after a
                # gap. The schedule defers the excess; the guard below refuses
                # ANY schedule that would still pay over the limit -- it runs
                # before a single bucket is decremented, so a non-compliant
                # draw crashes the run instead of being paid.
                duration = ctx.config.resp_study_duration_years
                limit = eap_payment_limit(ctx.calendar_year, 'qualifying') if ctx.calendar_year in eap_limited_years(child_cfg, first_year, duration) else None
                draw = resp_annual_withdrawal(*held, years_left, eap_limit=limit)
                assert_eap_within_limit(draw['eap'], limit, child_index=i,
                                        calendar_year=ctx.calendar_year)
                contrib_i -= draw['contributions_withdrawn']
                cesg_i -= draw['cesg_withdrawn']
                qesi_i -= draw['qesi_withdrawn']
                bal -= (draw['pse'] + draw['eap'])
                wound_down = years_left == 1
                resp_pse_paid += draw['pse']
                resp_eap_paid += draw['eap']
                resp_study_proceeds += draw['pse'] + draw['eap']
                fired = True
            elif (contrib_i + cesg_i + qesi_i + bal) > 1e-6 and (
                    has_aged_out
                    or (not ctx.config.resp_used_for_education and ctx.calendar_year >= first_year)):
                lifetime_remaining = max(
                    0.0,
                    RESPCalculator.AIP_RRSP_TRANSFER_LIFETIME_MAX
                    # Transfers made before this projection have no contract
                    # field yet (#572); the counter starts at zero.
                    - ws.opening_resp_aip_rrsp_transferred
                    - resp_aip_rrsp_transfer,
                )
                collapse = resp_collapse_aip(
                    held.cesg, held.qesi, held.earnings, ctx.primary_marginal_rate,
                    rrsp_room=ws.new_rrsp_room + ws.new_spouse_rrsp_room,
                    lifetime_transfer_remaining=lifetime_remaining,
                )
                transfer = collapse['rrsp_transfer']
                primary_transfer = min(transfer, max(0.0, ws.new_rrsp_room))
                spouse_transfer = transfer - primary_transfer
                ws.new_rrsp_bal += primary_transfer
                ws.new_rrsp_room = max(0.0, ws.new_rrsp_room - primary_transfer)
                ws.new_spouse_rrsp_bal += spouse_transfer
                ws.new_spouse_rrsp_room = max(
                    0.0, ws.new_spouse_rrsp_room - spouse_transfer)
                resp_aip_rrsp_transfer += transfer
                resp_pse_paid += held.contributions
                resp_aip_tax += collapse['aip_tax']
                # Issue #568: the collapse's cash leg must reach the balance
                # sheet, or the comparison against a transfer has no basis.
                # Returned contributions are tax-free; the untransferred AIP
                # arrives net of its ordinary tax and 20% additional tax.
                # The transferred slice went to the RRSP above instead.
                cash_proceeds = held.contributions + collapse['net_aip']
                ws.new_nonreg_bal += cash_proceeds
                ws.new_nonreg_acb += cash_proceeds
                bal = 0.0
                contrib_i -= held.contributions
                cesg_i -= held.cesg
                qesi_i -= held.qesi
                wound_down = True
                fired = True

        if bal < -1e-6:
            raise ValueError(
                f"The RESP of child {i} paid out {-bal:,.2f} more than it held in "
                f"{ctx.calendar_year} (issue #887).")
        if wound_down and bal <= 1e-6:
            # What is still recorded was lost by the investments and can't come back.
            contributions_lost += contrib_i
            grants_lost += cesg_i + qesi_i
            contrib_i = cesg_i = qesi_i = 0.0
        new_resp_balances.append(max(0.0, bal))
        new_resp_contributions.append(max(0.0, contrib_i))
        new_resp_cesg.append(max(0.0, cesg_i))
        new_resp_qesi.append(max(0.0, qesi_i))

    ws.new_resp_balances = new_resp_balances
    ws.new_resp_contributions = new_resp_contributions
    ws.new_resp_cesg = new_resp_cesg
    ws.new_resp_qesi = new_resp_qesi
    ws.resp_eap_paid = resp_eap_paid
    ws.resp_pse_paid = resp_pse_paid
    ws.resp_aip_tax = resp_aip_tax
    ws.resp_aip_rrsp_transfer = resp_aip_rrsp_transfer
    ws.resp_contributions_lost = _more_than_a_cent(contributions_lost)
    ws.resp_grants_lost = _more_than_a_cent(grants_lost)
    ws.new_resp_aip_rrsp_transferred = (
        ws.opening_resp_aip_rrsp_transferred + resp_aip_rrsp_transfer)
    if resp_study_proceeds > 0:
        _reinvest_study_withdrawals(ws, ctx, resp_study_proceeds)
    return fired


def summarize_resp_loss(results, start_year: int) -> List[Dict]:
    """Each year an RESP paid out its last dollar with a loss: the calendar year, and the
    contributions and grants that the investments had lost (issue #887).

    ``results`` holds ``YearResult`` objects, or the dicts a ranking row keeps of them.
    """
    rows = [row if isinstance(row, dict) else vars(row) for row in results]
    return [{'year': start_year + row['year'] - 1,
             'contributions': row['resp_contributions_lost'],
             'grants': row['resp_grants_lost']}
            for row in rows if row['resp_contributions_lost'] + row['resp_grants_lost'] > 0.0]


def worst_resp_loss(summaries) -> List[Dict]:
    """The summary of the plan whose RESPs lost the most, or an empty list."""
    return max(summaries, default=[],
               key=lambda found: sum(loss['contributions'] + loss['grants'] for loss in found))
