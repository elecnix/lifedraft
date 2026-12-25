"""The ``solvency`` rule: was any of it affordable, and what had to be sold.

Dead last but one in ``RULE_ORDER`` (only the year-end AMT assessment follows):
the only rule that checks whether everything every earlier rule booked was
actually payable out of this year's cash flow, sizes the emergency reserve, and
may force-liquidate through the waterfall to close a shortfall.

The outflow-side pure helpers it composes live here with it: the dated,
finite-term living-cost segments (#760) and their seasonal monthly vector
(#882), a mid-horizon property purchase's cash outflow (#696), the recurring
carrying cost of owning a non-principal property (#1010), and the locked
(not-yet-liquid) balance a pot cannot contribute (#823).

Split out of ``simulation_rules.py``; the rule body is unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from liquidation_waterfall import months_covered, reserve_target
from member_config import find_member_by_role
from owned_accounts import (
    Group, Kind, accounts_in_progress, lif_room_left, store_in_progress)
from rule_registry import RuleContext, YearWorkingState, rule
from rules_debt import private_loan_interest_cash

if TYPE_CHECKING:
    from countries.canada.retirement_transition import DrawdownResult


def _still_locked(ctx: 'RuleContext', kind: str, owner: Optional[str] = None) -> float:
    """Issue #823: the total balance still locked (not yet liquid) for the
    ``kind`` pot in ``ctx.calendar_year``.

    Sums the ``balance`` of every account of ``kind`` that declared
    ``locked_until`` whose owner has NOT yet reached the account's
    ``unlock_age`` this year. After the owner passes the unlock age the
    balance is liquid and contributes 0 here. Returns 0.0 when no account of
    ``kind`` declared ``locked_until`` (today's fully-liquid behaviour,
    golden). DP#1: the owner's age is ``calendar_year - owner_birth_year``.

    ``owner`` is a person's id, and keeps only their accounts (issue #691).
    """
    locked = ctx.config.account_locked
    entries = locked.get(kind) if locked else None
    if not entries:
        return 0.0
    year = ctx.calendar_year
    total = 0.0
    for e in entries:
        if owner is not None and e['owner'] != owner:
            continue
        owner_age = year - e.get('owner_birth_year', year)
        if owner_age < e.get('unlock_age', 0):
            total += e.get('balance', 0.0)
    return total


def _fhsa_buyers(ctx: 'RuleContext') -> set:
    """Issue #720: who buys a first home this year. Their FHSA then comes out tax-free
    toward the price, but only after the cash check (#711), and selling it in the
    check would charge tax on it for nothing."""
    return {p['buyer'] for p in ctx.config.first_home_purchases
            if p['year'] == ctx.calendar_year}


def taxable_income_so_far(ws: YearWorkingState, ctx: 'RuleContext', role: str) -> float:
    """Issue #691: the income that ``role``'s emergency sale is taxed on top of.

    A retired adult starts from QPP and pension, as the planned withdrawal does. A
    working adult starts from this year's taxable income, less the RRSP deductions
    claimed and the interest deducted. Both add what the year already took out or
    sold for them. OAS is left out, because its recovery is priced apart.

    What this leaves out, as the planned withdrawal does: a retired adult's rent, loan
    interest received and RRSP deductions, and Quebec's limit on the interest that a
    borrower deducts."""
    if role == 'primary':
        retired, start = ctx.primary_retired, ctx.primary_taxable_income
        pension = ws.drawdown_other_taxable_income_primary
        # The pot that these two sold is the first adult's, as is the interest.
        interest = ws.sm_interest_deduction
        added = (ws.drawdown_taxable_primary + ws.heloc_servicing_taxable
                 + ws.loan_prepayment_taxable)
    else:
        retired, start = ctx.spouse_retired, ctx.spouse_taxable_income
        pension = ws.drawdown_other_taxable_income_spouse
        interest = 0.0
        added = ws.drawdown_taxable_spouse
    if retired:
        base = pension
    else:
        base = max(0.0, start - ws.rrsp_deducted_by_owner.get(role, 0.0) - interest)
    return max(0.0, base + added + ws.forced_taxable_by_owner.get(role, 0.0)
               + ws.sale_taxable_by_owner.get(role, 0.0))


# Issue #760: the ANNUAL amount a dated, finite-term living-cost segment
# contributes in one calendar year, as a module-level pure function (DP#3) so
# apply_solvency has ONE spelling of the day-count blend. A segment is an
# annual recurring amount active over the half-open window [from, to); for a
# given calendar year Y it contributes ``amount * (days of [from, to) ∩ Y) /
# (days in Y)`` -- the outflow-side analog of #674's dated income windows.
# ``to = None`` means perpetual (active through year-end and beyond); a
# non-null ``to`` means the expense ENDS there and contributes $0 from that
# date on (never carried to the horizon the way annual_living_costs is). A
# segment whose window does not touch Y at all (before ``from``, or on/after a
# non-null ``to``) contributes 0.0. Leap years are exact (days-in-year is
# 365 or 366, from the calendar), so the blend never approximates to a flat
# 1/365.
def _property_purchase_outflow_in_year(config, calendar_year: int) -> float:
    """Issue #696 (epic #690 bite 5): the total cash outflow the household's
    dated property purchases require in ``calendar_year`` -- the couple's down
    payment (``net_equity``) plus its share of ``closing_costs`` for each
    property whose ``purchase.year`` is this year. Zero in every other year and
    for every property held from year 0 (no ``purchase``), so a household with
    no mid-horizon purchase is byte-for-byte today (DP#32). The purchased
    property's equity enters the balance sheet the same year
    (``simulation_state._property_equity_for_year``); charging the down payment
    here draws it from the liquidation waterfall, conserving money (DP#18)."""
    total = 0.0
    for prop in config.properties:
        purchase = prop.get('purchase')
        if purchase is not None and purchase['year'] == calendar_year:
            total += prop['net_equity'] + purchase['closing_costs']
    return total


def dated_cash_in_year(config, calendar_year: int) -> Tuple[float, float]:
    """Issue #625: ``(received, spent)``, the year's dated cash flows.

    ``config.cash_flows`` holds the document's ``cash_flows[]``, the insurance
    premiums and the transaction costs, each as a signed amount. Both totals are
    positive and neither is netted against the other. This is the one place that
    sums the list: the prologues add the difference to the year's savings, and
    ``apply_solvency`` counts each side in the cash check."""
    received = spent = 0.0
    for flow in config.cash_flows:
        if flow['year'] != calendar_year:
            continue
        if flow['amount'] >= 0:
            received += flow['amount']
        else:
            spent -= flow['amount']
    return received, spent


# Issue #1010 (epic #956): the ANNUAL recurring carrying-cost outflow a
# NON-principal property charges in ``calendar_year`` -- property tax,
# maintenance, insurance, condo/HOA -- the holding cost of owning the home,
# modelled as a per-property attribute the way ``rental_facts.expenses_annual``
# models a rental's T776 operating expense. A module-level pure function
# (DP#3) so apply_solvency has ONE spelling of the ownership-window gate.
#
# Active over the OWNERSHIP WINDOW: from the purchase year if the property was
# bought mid-horizon (#696), else the projection ``start_year`` (held from year
# 0, the #692 path), THROUGH the sale year (#956 bite B): a property sold mid-
# horizon charges its carrying cost UP TO but not including the sale year (the
# property leaves the balance sheet in the sale year and its net proceeds
# replace it -- there is nothing left to carry). The gate mirrors
# ``_property_equity_for_year`` exactly (purchase-then-sale ordering, so a sold
# property charges nothing in its sale year regardless of appreciation) --
# DP#9, one spelling of the ownership window.
#
# The outflow is the couple's share of the flat ``annual_amount`` (already scaled
# at map time by ``couple_share``, mirroring ``purchase.closing_costs``) PLUS
# ``fraction_of_value`` applied to the couple's share of the property's CURRENT
# (appreciating) gross value. The gross value compounds at ``appreciation_rate``
# from the ownership year exactly as ``_property_disposition_for`` prices a
# sale's ``P_gross`` (``value_share * (1+rate)**years_held``), so a carrying
# cost declared as a % of value tracks the appreciating asset, not a static
# snapshot -- the composition with appreciation the issue asks for.
#
# Absence-safe (DP#32): a property with no ``carrying_costs`` (the #692/#696/
# #956 default, incl. the golden fixture) returns 0.0 and never reads
# ``value_share``/``appreciation_rate`` -- so a household that declares no
# carrying cost is byte-identical to today. A declared ``{}`` (both components
# null) is a real $0 and also returns 0.0. ``fraction_of_value == 0.0`` is a
# real zero (0% of value) and is skipped, never coerced via ``or``. The flat
# ``annual_amount == 0`` (a real zero) adds 0.0 and is read explicitly.
def _property_carrying_cost_in_year(prop: Dict[str, Any],
                                    calendar_year: int,
                                    start_year: int) -> float:
    cc = prop.get('carrying_costs')
    if cc is None:
        return 0.0
    purchase = prop.get('purchase')
    sale = prop.get('sale')
    # Ownership window -- mirrors _property_equity_for_year's gate exactly
    # (DP#9): not yet owned before the purchase year, gone from the sale year
    # on (nothing left to carry in the sale year itself).
    owned_from = purchase['year'] if purchase is not None else start_year
    if calendar_year < owned_from:
        return 0.0
    if sale is not None and calendar_year >= sale['year']:
        return 0.0
    total = 0.0
    amount = cc.get('annual_amount')
    if amount is not None:
        total += amount
    fraction = cc.get('fraction_of_value')
    if fraction is not None and fraction != 0.0:
        # The couple's share of the CURRENT gross value, appreciating from the
        # ownership year (the SAME compounding _property_disposition_for uses
        # for a sale's P_gross). value_share is carried by the adapter whenever
        # fraction_of_value is non-null (input_contract._map_owned_properties),
        # so it is present here by construction.
        value_share = prop['value_share']
        rate = prop.get('appreciation_rate')
        if rate is None or rate == 0.0:
            gross = value_share
        else:
            years_held = max(0, calendar_year - owned_from)
            gross = value_share * ((1.0 + rate) ** years_held)
        total += fraction * gross
    return total


def _total_carrying_cost_in_year(config, calendar_year: int, start_year: int) -> float:
    """The aggregate recurring carrying-cost outflow across every non-principal
    property in ``calendar_year`` -- the loop wrapper apply_solvency calls, so
    the rule cites ONE function (DP#9). Zero for a household that declares no
    carrying costs on any property, byte-for-byte today (DP#32)."""
    total = 0.0
    for prop in config.properties:
        total += _property_carrying_cost_in_year(prop, calendar_year, start_year)
    return total

def _expense_segment_contribution_in_year(segment: Dict[str, Any],
                                          calendar_year: int) -> float:
    from datetime import date
    # Issue #882: an OPTIONAL intra-year SEASONALITY. When the segment declares
    # ``active_months`` (a subset of 1..12), its ANNUAL ``amount`` is spent in
    # equal shares across ONLY those months (heating that runs Nov-Mar, a
    # property-tax bill paid each July) and the within-year pattern is resolved
    # at MONTHLY granularity -- the year's charge is the sum of the active
    # months touched by the [from, to) window. Absent the key the segment is
    # active every day of the window and the untouched day-count blend below
    # runs, byte-for-byte #760 (DP#32 no-op when undeclared).
    active_months = segment.get('active_months')
    if active_months is not None:
        return sum(_expense_segment_monthly_outflows(segment, calendar_year))
    start = segment['from']
    if not isinstance(start, date):
        start = date.fromisoformat(start)
    end = segment['to']
    if end is not None and not isinstance(end, date):
        end = date.fromisoformat(end)
    year_start = date(calendar_year, 1, 1)
    next_year_start = date(calendar_year + 1, 1, 1)  # exclusive upper bound
    win_start = max(start, year_start)
    win_end = next_year_start if end is None else min(end, next_year_start)
    if win_end <= win_start:
        return 0.0
    days_active = (win_end - win_start).days
    days_in_year = (next_year_start - year_start).days
    return segment['amount'] * days_active / days_in_year


# Issue #882: the 12-length vector (one entry per calendar month) of the amount
# a SEASONAL segment charges in ``calendar_year``, at monthly resolution.
# ``amount`` is the ANNUAL figure split evenly over the declared active months;
# a month contributes its ``amount / len(active_months)`` share prorated by the
# days of that month falling inside the [from, to) window (so a boundary month
# the window enters or leaves mid-way stays day-exact, and an active month
# before ``from`` or on/after a non-null ``to`` contributes 0). Summed, this is
# the year's charge (``_expense_segment_contribution_in_year``); its PEAK entry
# sizes the emergency reserve (``apply_solvency``) so a concentrated seasonal
# bill is bridged at its peak month, not its annual average. Only called for a
# segment that declares ``active_months`` -- there is no monthly vector for a
# non-seasonal segment (its cost is a continuous day-count, not a monthly one).
def _expense_segment_monthly_outflows(segment: Dict[str, Any],
                                      calendar_year: int) -> List[float]:
    from datetime import date
    active_months = segment['active_months']
    start = segment['from']
    if not isinstance(start, date):
        start = date.fromisoformat(start)
    end = segment['to']
    if end is not None and not isinstance(end, date):
        end = date.fromisoformat(end)
    per_month = segment['amount'] / len(active_months)
    outflows = [0.0] * 12
    for month in active_months:
        month_start = date(calendar_year, month, 1)
        month_end = (date(calendar_year + 1, 1, 1) if month == 12
                     else date(calendar_year, month + 1, 1))
        win_start = max(month_start, start)
        win_end = month_end if end is None else min(month_end, end)
        if win_end <= win_start:
            continue
        days_active = (win_end - win_start).days
        days_in_month = (month_end - month_start).days
        outflows[month - 1] = per_month * days_active / days_in_month
    return outflows


#: The order of an emergency sale, and the name that the report gives each step.
#: Issue #720: the LIF and the FHSA come last, so nothing changes for a household
#: with other money. A LIRA is left out because it is locked until it becomes a
#: LIF, and an RESP because it is meant for the children's studies.
_SALE_ORDER = {'non_reg': 'non_reg', 'tfsa': 'tfsa', 'rrsp': 'registered',
               'lif': 'lif', 'fhsa': 'fhsa'}
_SOURCE_OF_BALANCE = {
    'non_reg_balance': 'non_reg',
    'tfsa_primary_balance': 'tfsa', 'tfsa_spouse_balance': 'tfsa',
    'rrsp_balance': 'registered', 'spousal_rrsp_balance': 'registered',
    'spouse_rrsp_balance': 'registered',
    'lif_balance': 'lif', 'lif_spouse_balance': 'lif',
    'fhsa_balance': 'fhsa', 'fhsa_spouse_balance': 'fhsa',
}
_LAST_RESORT_KEYS = {
    (Kind.LIF, 'primary'): 'lif_balance', (Kind.LIF, 'spouse'): 'lif_spouse_balance',
    (Kind.FHSA, 'primary'): 'fhsa_balance', (Kind.FHSA, 'spouse'): 'fhsa_spouse_balance',
}


def _person_id(ctx: 'RuleContext', role: str) -> str:
    member = find_member_by_role(ctx.config.family_members, role)
    return role if member is None else member.get('id', role)


def _last_resort_ids(ws: YearWorkingState, ctx: 'RuleContext') -> Dict[str, str]:
    """The couple's LIF and FHSAs: the withdrawal plan's key -> the account's id."""
    role_of = {_person_id(ctx, role): role for role in ('primary', 'spouse')}
    ids = {}
    for kind in (Kind.LIF, Kind.FHSA):
        for account in accounts_in_progress(ws, ctx.config).each(Group.COUPLE, kind):
            (owner, _), = account.owners
            ids[_LAST_RESORT_KEYS[kind, role_of[owner]]] = account.id
    return ids


def _sellable(ws: YearWorkingState, ctx: 'RuleContext') -> Dict[str, float]:
    """What an emergency sale may take from each account of the couple.

    Issue #823: a balance whose account declared ``locked_until`` is left out
    until its owner reaches the unlock age. Issue #691: account by account, so
    one person's locked shares never hold back the other's RRSP."""
    primary, spouse = _person_id(ctx, 'primary'), _person_id(ctx, 'spouse')

    def free(balance: float, kind: str, owner: str) -> float:
        return max(0.0, balance - _still_locked(ctx, kind, owner))

    sellable = {
        'non_reg_balance': max(0.0, ws.new_nonreg_bal - _still_locked(ctx, 'non_reg')),
        'tfsa_primary_balance': free(ws.new_tfsa_p_bal, 'tfsa', primary),
        'tfsa_spouse_balance': free(ws.new_tfsa_sp_bal, 'tfsa', spouse),
        'rrsp_balance': free(ws.new_rrsp_bal, 'rrsp', primary),
        'spousal_rrsp_balance': free(ws.new_spousal_rrsp_bal, 'spousal_rrsp', spouse),
        'spouse_rrsp_balance': free(ws.new_spouse_rrsp_bal, 'rrsp', spouse),
    }
    buyers = _fhsa_buyers(ctx)
    accounts = {a.id: a for a in accounts_in_progress(ws, ctx.config).each(Group.COUPLE)}
    for key, account_id in _last_resort_ids(ws, ctx).items():
        account = accounts[account_id]
        (owner, _), = account.owners
        if account.kind is Kind.LIF:
            sellable[key] = free(account.balance, 'lira', owner)
        elif owner not in buyers:
            sellable[key] = free(account.balance, 'fhsa', owner)
    return sellable


def plan_sale(ws: YearWorkingState, ctx: 'RuleContext', net_need: float) -> DrawdownResult:
    """Issue #691: what the couple must sell to have ``net_need`` more to spend
    this year. It only reads: ``sell_for_cash`` is the sale itself.

    It is the planned withdrawal's own calculation, so both cost the same. Each
    sale is taxed through its owner's brackets, on top of that person's income so
    far, and replaces the OAS that it makes them give back. ``cash_from`` says
    what is left to spend."""
    from countries.canada.retirement_transition import DrawdownResult, plan_drawdown_net
    sellable = _sellable(ws, ctx)
    if net_need <= 0 or not any(sellable.values()):
        return DrawdownResult()
    if not ctx.year_brackets:
        raise ValueError(f'no tax brackets for {ctx.calendar_year}: '
                         'an emergency sale cannot be taxed')
    investments = sellable['non_reg_balance']
    # The part that can be sold carries its share of the cost.
    cost = ws.new_nonreg_acb * investments / ws.new_nonreg_bal if investments > 0 else 0.0
    plan = plan_drawdown_net(
        net_need, list(_SALE_ORDER), sellable, investments, cost,
        marginal_rate=0.0,  # read only without brackets, which is refused above
        cg_inclusion=ctx.config.capital_gains_inclusion,
        brackets=ctx.year_brackets,
        oas_clawback_threshold=ws.drawdown_oas_threshold,
        per_member={
            role: {'other_taxable_income': taxable_income_so_far(ws, ctx, role),
                   'oas_gross': oas,
                   'oas_taken_back': ws.oas_taken_back_by_owner.get(role, 0.0)}
            for role, oas in (('primary', ws.drawdown_oas_gross_primary),
                              ('spouse', ws.drawdown_oas_gross_spouse))},
        lif_max_withdrawal=lif_room_left(ws),
        # The losses of past years don't lower this tax yet (#140).
        cg_loss_offset=0.0,
        fhsa_taxable=True)
    # With nothing to sell, no OAS is taken back. What the pension alone makes
    # someone owe in a year without a withdrawal is #329's.
    return plan if plan.total_withdrawn > 0 else DrawdownResult()


def cash_from(plan: DrawdownResult) -> float:
    """What a sale leaves to spend, once it has replaced the OAS it cost. Zero when
    it can't even do that: see ``_oas_not_replaced``."""
    return max(0.0, plan.net_delivered - plan.oas_clawback)


def _oas_not_replaced(plan: DrawdownResult) -> float:
    return max(0.0, plan.oas_clawback - plan.net_delivered)


def sell_for_cash(ws: YearWorkingState, ctx: 'RuleContext',
                  net_need: float) -> Tuple[DrawdownResult, List[dict]]:
    """Issue #691: sell what ``plan_sale`` says, and return the plan and its steps.

    The accounts, the income, the OAS and the LIF's yearly maximum are all up to
    date afterwards, so a second sale in the same year starts from there. The year's
    totals (steps, tax, gain, loss, OAS given back) include it already. The caller
    says what the cash was for: ``solvency_shortfall`` and ``solvency_covered`` are
    the cash check's own, and ``summarize_solvency`` lists the accounts sold only in a
    year with a shortfall. A sale must come before the rules that read a gain or a
    loss: ``superficial_loss``, ``capital_loss`` and ``amt``."""
    plan = plan_sale(ws, ctx, net_need)
    return plan, _book_sale(ws, ctx, plan)


def _book_sale(ws: YearWorkingState, ctx: 'RuleContext', plan: DrawdownResult) -> List[dict]:
    """Take the sale out of the accounts and the OAS, add it to the year's totals, and
    return its steps."""
    taken = {key: -delta for key, delta in plan.balance_deltas.items()}

    def left(balance: float, key: str) -> float:
        return max(0.0, balance - taken[key]) if key in taken else balance

    if 'non_reg_balance' in taken:
        ws.new_nonreg_bal = left(ws.new_nonreg_bal, 'non_reg_balance')
        # The cost falls dollar for dollar, as in apply_retirement_drawdown (#695).
        ws.new_nonreg_acb = left(ws.new_nonreg_acb, 'non_reg_balance')
    ws.new_tfsa_p_bal = left(ws.new_tfsa_p_bal, 'tfsa_primary_balance')
    ws.new_tfsa_sp_bal = left(ws.new_tfsa_sp_bal, 'tfsa_spouse_balance')
    ws.new_rrsp_bal = left(ws.new_rrsp_bal, 'rrsp_balance')
    ws.new_spousal_rrsp_bal = left(ws.new_spousal_rrsp_bal, 'spousal_rrsp_balance')
    ws.new_spouse_rrsp_bal = left(ws.new_spouse_rrsp_bal, 'spouse_rrsp_balance')
    last_resort = {account_id: taken[key]
                   for key, account_id in _last_resort_ids(ws, ctx).items() if key in taken}
    if last_resort:
        accounts = accounts_in_progress(ws, ctx.config)
        for account in accounts.each(Group.COUPLE):
            if account.id in last_resort:
                accounts = accounts.with_balance(
                    account.id, max(0.0, account.balance - last_resort[account.id]))
        store_in_progress(ws, accounts)
    ws.oas_income -= plan.oas_clawback
    ws.solvency_oas_taken_back += plan.oas_clawback
    ws.solvency_taxable += plan.taxable_withdrawn
    # Signed (#140): the minimum tax and the loss ledger need a loss as well as a gain.
    ws.solvency_realized_gain += plan.realized_capital_gain + plan.realized_capital_loss
    from_lif = {role: taken[key] for (kind, role), key in _LAST_RESORT_KEYS.items()
                if kind is Kind.LIF and key in taken}
    for so_far, more in ((ws.sale_taxable_by_owner, plan.taxable_by_owner),
                         (ws.emergency_taxable_by_owner, plan.taxable_by_owner),
                         (ws.oas_taken_back_by_owner, plan.oas_clawback_by_owner),
                         (ws.lif_drawn_by_owner, from_lif)):
        for role, amount in more.items():
            so_far[role] = amount + (so_far[role] if role in so_far else 0.0)

    steps: Dict[str, dict] = {}
    for key, gross in taken.items():
        source = _SOURCE_OF_BALANCE[key]
        step = steps.setdefault(source, {'source': source, 'gross_drawn': 0.0,
                                         'net_proceeds': 0.0, 'tax': 0.0, 'realized_gain': 0.0})
        tax = plan.tax_by_balance[key]
        step['gross_drawn'] += gross
        step['net_proceeds'] += gross - tax
        step['tax'] += tax
        if source == 'non_reg':
            step['realized_gain'] = plan.realized_capital_gain + plan.realized_capital_loss
    _report_steps(ws, list(steps.values()))
    return list(steps.values())


def _report_steps(ws: YearWorkingState, steps: List[dict]) -> None:
    """Add these steps to what the year reports."""
    ws.solvency_liquidations = ws.solvency_liquidations + steps
    # Issue #834: in Quebec, a gain here would let the owner deduct interest that waits. It
    # doesn't until one return prices the whole year (#329).
    ws.solvency_tax_paid += sum(step['tax'] for step in steps)
    ws.solvency_realized_loss += sum(min(0.0, step['realized_gain']) for step in steps)


@rule('solvency')
def apply_solvency(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """The cash-flow identity (issue #679), enforced every year, and what
    actually happens when it fails.

    ``after_tax_income + drawdowns >= debt_service + living_costs +
    contributions`` must hold. Every earlier rule in this fold clamps
    contributions to available ROOM (RRSP/TFSA limits) -- never to
    affordability. This rule is the one place that asks whether the money
    for everything already booked this year actually existed, and if it
    did not, forces a real liquidation to cover the difference, in a fixed
    order, each with its real cost (``liquidation_waterfall.py``):
    emergency reserve -> revolving credit facility -> non-registered
    (capital-gains tax, realised losses reported honestly) -> TFSA ->
    registered (fully taxable, at whatever this year's rate is -- the
    worst possible time, not a chosen one) -> LIF, up to its yearly legal
    maximum, and FHSA, both fully taxable (issue #720).

    Runs LAST in ``RULE_ORDER``: it must see the post-growth,
    post-contribution, post-drawdown state every other rule in this fold
    produced, because it may itself further reduce those very balances to
    fund a shortfall none of them checked for.

    Issue #648: runs every year. When ``household_budget.annual_living_costs`` is not
    declared, a working year is charged for everything else it owes, and the year is
    stamped ``living_costs_known`` False: a shortfall is real, and the lack of one
    proves nothing. The budget term is absent, never coerced from a missing input
    (DP#32), and an absent budget never reads as a solvent household.

    **Issue #689 closed the representability gap** (the waterfall's second
    step used to be structurally $0: ``personal_loan`` forbade a ``limit``
    and required an ``amortization``; ``heloc`` required collateral -- a
    revolving, unsecured, interest-only credit facility could not be written
    into the input contract at all). ``liabilities[kind=line_of_credit]`` now
    maps onto ``SimulationConfig.credit_facility_limit``, and this rule draws
    it -- BEFORE any asset below it -- whenever the household is short. A
    household that has not declared one still sets
    ``ws.solvency_credit_facility_unrepresentable = True`` on a shortfall
    year, so the report can say the household's real resilience MAY be
    understated by an undeclared real-world facility -- that is a fact about
    the INPUT now, not a structural gap in the engine.

    Deliberately NOT the same facility as the mortgage-paired HELOC
    (``margin_available``/``heloc_balance``): a HELOC is a *secured* product
    carved out of the same registered charge as the mortgage (#664/#681),
    and its balance's tax deductibility is TRACED by use (ITA s.20(1)(c),
    ``countries/canada/debt.py``). Drawing it here, for a personal shortfall,
    would poison that tracing and model a different product than the one
    being asked about. The credit facility this rule draws is its own thing
    -- secured or not (``SimulationConfig.credit_facility_secured``), priced
    at its own declared rate, with no investment-purpose tracing at all.

    Interest on whatever is drawn CAPITALIZES onto the balance every
    subsequent year (this rule computes it every year, not only shortfall
    years, so a balance drawn in year N keeps compounding in year N+1 even
    if N+1 is solvent) -- a documented simplification (DP#30): this facility
    is a rarely-touched backstop, not the household's primary borrowing
    instrument, and the engine already services HELOC interest in cash where
    that distinction actually changes strategy rankings (issue #681).
    """
    # issue #763: the cash-flow identity's debt-service term is BOTH the
    # mortgage payment AND the closed-end consumer loans' payment -- a car
    # payment the household must make is the same kind of essential outflow
    # the mortgage payment is, and the #758 reserve/runway target is sized
    # against the same combined figure (SimState.initial sizes the year-0
    # reserve off _annual_debt_service + _annual_consumer_loan_service).
    # issue #759: the installment plan's payment joins the SAME non-
    # compressible debt-service channel -- a contractual payment plan the
    # household is legally bound to is exactly the essential outflow a
    # reserve/runway exists to bridge, and it does NOT compress under an
    # income shock (contrast #761's discretionary split, which compresses
    # annual_living_costs). It is added here, beside the consumer-loan
    # payment, so the identity's debt-service term and the reserve sizing
    # see all three must-pay outflows at once.
    # Issue #967: the second-property mortgage's payment joins the SAME
    # non-compressible debt-service channel -- a mortgage the household must
    # service is exactly the essential outflow the principal mortgage, consumer
    # loans, and installments already are, and the #758 reserve/runway target
    # is sized against the same combined figure.
    # Issue #712: so is the interest on money borrowed from an individual.
    _, private_loan_interest_paid = private_loan_interest_cash(ctx.config)
    consumer_debt_service = (ws.consumer_loan_payment + ws.installment_payment
                             + ws.second_property_mortgage_payment
                             + private_loan_interest_paid)
    # Issue #760: dated, finite-term living-cost segments layered ON TOP OF the
    # perpetual `living_costs` scalar (a private-school tuition that ENDS when a
    # child ages out, childcare, a term expense that stops). Each active segment
    # contributes its ANNUAL amount prorated by the days of [from, to) falling
    # in this calendar year (day-count blend -- the outflow-side analog of
    # #674's dated income windows; simulation_rules._expense_segment_
    # contribution_in_year), and STOPS after a non-null `to` (reverts to $0,
    # never carried to the horizon). Split by each segment's own
    # non_discretionary flag: a non-discretionary segment (tuition, childcare)
    # is a must-pay essential outflow that sizes the reserve and never
    # compresses; a discretionary one (non_discretionary=false) compresses to
    # zero under an income shock exactly as #761's scalar split does -- so the
    # flag lands on a real decision (DP#18) and its two values are genuinely
    # distinct (DP#32). Empty `expense_segments` -> both totals 0.0, byte-for-
    # byte today's behaviour (the golden invariant does not move).
    seg_nondiscretionary = 0.0
    seg_discretionary = 0.0
    # Issue #882: a per-month total of the NON-discretionary seasonal segments'
    # outflow, so the reserve can be sized on the PEAK month rather than the
    # annual average. Stays all-zero unless a segment declares active_months --
    # a non-seasonal segment has no monthly vector (DP#32 no-op when undeclared).
    seasonal_nondiscretionary_monthly = [0.0] * 12
    for _seg in ctx.config.expense_segments:
        _contribution = _expense_segment_contribution_in_year(_seg, ctx.calendar_year)
        if _contribution <= 0.0:
            continue
        if _seg['non_discretionary']:
            seg_nondiscretionary += _contribution
            if _seg.get('active_months') is not None:
                for _i, _amt in enumerate(
                        _expense_segment_monthly_outflows(_seg, ctx.calendar_year)):
                    seasonal_nondiscretionary_monthly[_i] += _amt
        else:
            seg_discretionary += _contribution
    # A discretionary segment compresses to zero under a dated income shock
    # (income_shock_active is False in retirement -- it is a working-life
    # detection -- so retirement charges every active segment in full).
    seg_discretionary_compressed = seg_discretionary if ctx.income_shock_active else 0.0
    seg_charged = seg_nondiscretionary + (seg_discretionary - seg_discretionary_compressed)
    ws.expense_segment_outflow = seg_charged
    ws.emergency_reserve_target = reserve_target(
        ctx.config.emergency_reserve_target_months,
        # Issue #760: a committed dated expense (tuition, childcare) is an
        # ESSENTIAL outflow the reserve must bridge; the discretionary portion
        # is compressible and does not inflate the reserve.
        annual_living_costs=ctx.living_costs + seg_nondiscretionary,
        annual_debt_service=ws.mort.get('total_payment', 0.0) + consumer_debt_service,
    )
    # Issue #882 (monthly-resolution reserve sizing): reserve_target above spreads
    # each non-discretionary segment's annual amount evenly over 12 months. For a
    # SEASONAL segment the year's cost concentrates into a few months, so the
    # reserve must bridge the PEAK month, not the average. Add the excess of the
    # peak seasonal month over that evenly-spread average, scaled by the same
    # target-months policy. For a non-seasonal household the monthly vector is
    # all zero -> premium 0.0 -> byte-for-byte #760 (DP#32 no-op when undeclared).
    _reserve_months = ctx.config.emergency_reserve_target_months
    if _reserve_months is not None and _reserve_months > 0 and any(
            seasonal_nondiscretionary_monthly):
        _peak = max(seasonal_nondiscretionary_monthly)
        _average = sum(seasonal_nondiscretionary_monthly) / 12.0
        ws.emergency_reserve_target += _reserve_months * (_peak - _average)
    # Issue #689: carries the credit facility's balance forward (with
    # interest capitalized) EVERY year, including years without a shortfall -- a
    # balance drawn in an earlier shock year must not evaporate just because
    # a later year is solvent.
    ws.new_credit_facility_balance = ws.opening_credit_facility_balance * (
        1.0 + (ctx.config.credit_facility_rate or 0.0)
    )
    ws.emergency_reserve_months_covered = months_covered(
        ws.new_emergency_reserve,
        # Issue #760: same essential-outflow base as the reserve target above.
        annual_living_costs=ctx.living_costs + seg_nondiscretionary,
        annual_debt_service=ws.mort.get('total_payment', 0.0) + consumer_debt_service,
    )

    # Issue #696 (epic #690 bite 5): a dated mid-horizon PROPERTY PURCHASE is a
    # cash outflow in its purchase year, funded like every other spend the
    # household cannot cover from income -- through THIS identity's liquidation
    # waterfall (this year's income surplus first, then a real account draw),
    # NOT a silent reduction of that year's contributions (which clamps at zero
    # and would let a down payment larger than the year's savings vanish,
    # inventing net worth). The outflow is the couple's DOWN PAYMENT (net_equity
    # = value less the mortgage originated against it) plus the couple's share
    # of CLOSING COSTS (both mapped by input_contract._map_owned_properties).
    # Money is conserved (DP#18): the whole outflow is charged to the identity
    # and sourced from real inflows/assets, never clamped away -- the same
    # discipline the mortgage payment and #760's dated expense segments already
    # have. The property's equity enters the balance sheet the SAME year
    # (simulation_state._property_equity_for_year): the down-payment dollars come
    # off the asset side (portfolio) and reappear as equity, while the closing
    # costs are a pure expense. It is a non-compressible, non-discretionary
    # one-time outflow (a signed purchase, not a lifestyle choice), so it does
    # not compress under an income shock. Zero in every year but a purchase year,
    # and for every property held from year 0 (no `purchase`) -> byte-for-byte
    # today's behaviour (DP#32).
    purchase_outflow = _property_purchase_outflow_in_year(
        ctx.config, ctx.calendar_year)
    # Issue #1010 (epic #956): a non-principal property's RECURRING carrying
    # costs (property tax, maintenance, insurance) are an annual cash outflow
    # over the ownership window, funded like every other spend the household
    # cannot cover from income -- through THIS identity's liquidation waterfall
    # (this year's income surplus first, then a real account draw), the SAME
    # discipline the #696 purchase outflow and #760 dated expense segments
    # already have. Money is conserved (DP#18): the whole outflow is charged to
    # the identity and sourced from real inflows/assets, never clamped away.
    # It is a non-compressible, non-discretionary recurring outflow (property
    # tax is a must-pay, not a lifestyle choice), so it does not compress under
    # an income shock. Zero in every year outside the ownership window and for
    # every property declaring no carrying costs (incl. the golden fixture) ->
    # byte-for-byte today's behaviour (DP#32).
    carrying_cost_outflow = _total_carrying_cost_in_year(
        ctx.config, ctx.calendar_year, ctx.config.start_year)
    # Issue #625: the prologue already moved the year's savings by these amounts,
    # so `contributions` holds what a bonus added and lacks what an expense took.
    # The cash itself is counted here, once: received in `available`, spent in
    # `spending_outflow`. Contributions stop at zero, so the part of an expense
    # that savings cannot pay falls on the rest of the income, then on the
    # waterfall. An expense is a committed bill: an income shock does not cut it.
    dated_cash_received, dated_cash_spent = dated_cash_in_year(
        ctx.config, ctx.calendar_year)
    # Issue #648: the identity runs every year, without a condition. A gate that listed
    # the bills which start it (#195, #625) missed the next one: debt payments, then
    # contributions above the net income, were paid by nobody until some other bill
    # started the check. An undeclared budget counts as no spending at all, so the
    # shortfall found is then the least it can be, and ``living_costs_known`` says so.
    debt_service = ws.mort.get('total_payment', 0.0) + consumer_debt_service
    # Issue #625: whether the spending charged below includes a living cost. When
    # False, a shortfall is real but the lack of one proves nothing. A declared 0 is
    # a known cost (DP#32). A retired year charges its spending target. Without a
    # declared one, a target of 0 only means that no earlier income is known; a budget
    # above 0 doesn't help there, because a retired year doesn't charge it.
    declared_target = (ctx.config.retirement_data or {}).get('spending_target')
    ws.living_costs_known = (
        (ws.retirement_spending_target > 0 or declared_target is not None
         or ctx.config.living_costs == 0)
        if ws.any_retired else ctx.config.living_costs is not None or ctx.living_costs > 0)

    contributions = (
        ws.p_rrsp_actual + ws.s_rrsp_actual + ws.sp_rrsp_actual
        + ws.p_tfsa_actual + ws.sp_tfsa_actual + ws.non_reg_alloc
        + ws.resp_alloc + ws.fhsa_actual + ws.further_fhsa_actual
        # Issue #576: the EAP/PSE proceeds reinvested by the RESP rule are a
        # contribution too. Their matching inflow appears in `available` below;
        # the map is empty when no study-year withdrawal occurred (DP#32).
        + sum(ws.resp_reinvestment.values())
    )
    # Borrowed money that was invested this year is an INFLOW as well as an
    # outflow: it arrives from the lender and leaves for the brokerage in the
    # same breath. `contributions` below already counts the outflow, so the
    # inflow must be counted too or the identity invents a shortfall that
    # never existed (see RuleContext.borrowed_investment). The DEBT it created
    # is not forgiven -- it is booked on the balance sheet and serviced, at
    # interest, in `debt_service` and the HELOC-interest rules, every year
    # after this one. That is where a leveraged strategy is made to pay.
    #
    # Issue #758 (the retirement double-count): in WORKING life the identity
    # charges the working-phase `living_costs` and counts after-tax
    # EMPLOYMENT income -- a shortfall there is a shock-induced cash-flow
    # crisis (what runway measures). In RETIREMENT the household funds its
    # spending BY drawing down assets (#707's drawdown), and the drawdown is
    # sized to `retirement_spending_target - (CPP+OAS+pension)`. Charging the
    # working `living_costs` here on top of the drawdown double-counts
    # spending: the household spends `retirement_spending_target` (usually
    # LOWER than the working budget), and CPP/OAS/pension -- netted out of the
    # drawdown's sizing -- are not added back to `available` (ctx.after_tax
    # _income is employment income only). The old form force-sold assets every
    # retirement year to cover spending that does not happen, corrupting the
    # solvency table, #707's decumulation output, and #758's runway.
    #
    # The correct retirement identity: charge `retirement_spending_target`
    # (what the drawdown is sized to) and count CPP+OAS+pension in available.
    # Then available = retirement_income + drawdown = spending_target, so
    # shortfall = debt_service (+ contributions) -- the REAL mortgage gap
    # only, no double-count, money still conserved (the waterfall funds the
    # real gap). #707 owns the "drawdown could not deliver the target" case.
    if ws.any_retired:
        # Issue #760: a dated segment still active in retirement (e.g. a
        # committed expense spanning into it) is a real outflow ON TOP OF the
        # retirement spending target -- charged in full (income_shock_active is
        # False in retirement, so nothing compresses). A segment that already
        # ended (`to` in an earlier year) contributes 0 here by construction.
        spending_outflow = (ws.retirement_spending_target + seg_charged
                            + purchase_outflow + carrying_cost_outflow
                            + dated_cash_spent  # Issue #625
                            # Issue #142: the s.20(1)(e) management fees are
                            # a real annual cash outflow on the declared
                            # pots -- non-compressible (a must-pay contract
                            # fee, not a lifestyle choice), waterfall-funded,
                            # money conserved (DP#18). 0.0 for a household
                            # that declares no fee (the golden path, DP#32).
                            + ws.management_fee)
        available = (ctx.after_tax_income + ws.drawdown_net_delivered
                     + ws.cpp_income + ws.oas_income + ws.pension_income
                     + dated_cash_received  # Issue #625
                     + ctx.borrowed_investment + ctx.free_cash_invested
                     # Issue #576: the EAP/PSE proceeds of a study-year RESP
                     # withdrawal, reinvested by the RESP rule. The destination
                     # contribution is already in `contributions` below, so the
                     # matching inflow must be counted too (the same
                     # inflow==outflow discipline as free_cash_invested).
                     # Empty outside a study year with a withdrawal (DP#32).
                     + sum(ws.resp_reinvestment.values())
                     # Issue #1001: the forced RRIF minimum's after-tax slice
                     # that funds the net spending target (priced in
                     # apply_retirement_income, split in apply_rrif_minimum).
                     # The discretionary drawdown is now sized to the residual
                     # shortfall AFTER this slice, so available still equals
                     # retirement_spending_target (money conserved). 0.0 in
                     # every pre-RRIF year and any year no forced minimum fires.
                     + ws.rrif_after_tax_to_spending
                     # Issue #967: a mid-horizon mortgage's ORIGINATED
                     # principal is an INFLOW in the purchase year (the
                     # mortgage funds the purchase: it arrives from the lender
                     # and leaves for the seller in the same breath, the same
                     # inflow==outflow discipline borrowed_investment uses).
                     # 0.0 in every year but a financed property's purchase
                     # year, and for a household with no financing (DP#32).
                     + ws.second_property_mortgage_originated
                     # epic #795 bite 3: the tuition_credit rule's per-member
                     # tax reduction (the credit reduces tax, so it raises
                     # after-tax income). 0.0 for a household that declares
                     # no tuition (the golden path) -- a strict no-op.
                     + ws.tuition_credit_applied_primary
                     + ws.tuition_credit_applied_spouse
                     # Issue #525: the `credits` rule's per-member reduction of
                     # the declared credits (medical, donations, solidarity).
                     # A non-refundable credit raises after-tax income; a
                     # refundable one is cash the household receives -- both
                     # are `available` here. 0.0 for a household that declares
                     # no credits block (the golden path, DP#32).
                     + ws.credits_applied_primary
                     + ws.credits_applied_spouse
                     # Issue #796: Quebec's limit on private loan interest.
                     - ws.qc_expense_limit_tax_primary
                     - ws.qc_expense_limit_tax_spouse
                     # Issue #1083: the s.20(1)(c) deduction's statutory saving
                     # on the primary's prologue-taxed rental/loan slice -- the
                     # tax the prologue already embedded in
                     # ``ctx.after_tax_income`` is lower by this amount, so it
                     # is added back here (the tuition_credit booking path).
                     # 0.0 unless the primary is retired AND the deduction
                     # exceeds the cpp+pension drawdown base (the golden
                     # household and every accumulation year: strict no-op).
                     + ws.sm_interest_nondrawdown_tax_saving
                     # Issue #570: the federal-only saving from an opening
                     # non-capital-loss vintage routed against rental/loan
                     # income (the current-charge field above is separate).
                     + ws.federal_non_capital_loss_nondrawdown_tax_saving)
        discretionary_compressed = seg_discretionary_compressed
    else:
        # Issue #761: under a dated INCOME SHOCK a household cuts DISCRETIONARY
        # spending first (restaurants, vacations, entertainment) and keeps
        # funding the non-discretionary core (groceries, utilities, insurance,
        # transport, medicine) plus debt service and committed installments
        # (#759). When the household declared household_budget.discretionary_fraction
        # AND this year's income is reduced below baseline by a decisions.income[]
        # override (ctx.income_shock_active), the identity charges only the
        # NON-discretionary portion; the discretionary portion is compressed
        # to ZERO -- a labelled, documented stress assumption (a household in
        # genuine distress stops dining out and taking vacations; it does not
        # stop buying groceries). The compression is reported on YearResult so
        # the assumption is visible, never silently absorbed (DP#32).
        #
        # No split declared (discretionary_fraction is None) OR no shock this
        # year -> spending_outflow is the full scalar, byte-for-byte today's
        # behaviour. The model_fidelity.runway_treats_all_spend_as_rigid
        # approximation fires in that case to name the "all rigid" assumption
        # explicitly; it is suppressed when a split IS declared, so the output
        # always states which assumption it is making.
        discretionary_compressed = 0.0
        frac = ctx.config.discretionary_fraction
        if (frac is not None and ctx.income_shock_active
                and 0.0 <= frac <= 1.0):
            discretionary_compressed = ctx.living_costs * frac
        # Issue #760: the dated segments' charged amount (net of any
        # discretionary segment compressed under this year's shock) is added on
        # top of the scalar spend; the compressed segment dollars join the
        # scalar's discretionary compression so YearResult reports the full
        # stress relief transparently (DP#32).
        spending_outflow = (
            (ctx.living_costs - discretionary_compressed) + seg_charged
            + purchase_outflow + carrying_cost_outflow
            + dated_cash_spent  # Issue #625
            # Issue #142: the management fees' cash outflow (see the retired
            # branch) -- 0.0 when no fee is declared (DP#32).
            + ws.management_fee)
        discretionary_compressed += seg_discretionary_compressed
        available = (ctx.after_tax_income + ws.drawdown_net_delivered
                     + dated_cash_received  # Issue #625
                     + ctx.borrowed_investment + ctx.free_cash_invested
                     # Issue #576: the study-year withdrawal's reinvested
                     # EAP/PSE is an inflow funding its own contribution (see
                     # the retired branch above). 0.0 when none (DP#32).
                     + sum(ws.resp_reinvestment.values())
                     # Issue #967: a mid-horizon mortgage's ORIGINATED
                     # principal is an INFLOW in the purchase year (the
                     # mortgage funds the purchase). 0.0 otherwise (DP#32).
                     + ws.second_property_mortgage_originated
                     # epic #795 bite 3: the tuition_credit rule's per-member
                     # tax reduction (0.0 for a no-tuition household).
                     + ws.tuition_credit_applied_primary
                     + ws.tuition_credit_applied_spouse
                     # Issue #525: the credits rule's reduction (0.0 for a
                     # household that declares no credits block).
                     + ws.credits_applied_primary
                     + ws.credits_applied_spouse
                     # Issue #796: Quebec's limit on private loan interest.
                     - ws.qc_expense_limit_tax_primary
                     - ws.qc_expense_limit_tax_spouse)
    # Issue #513: the principal repaid by a declared prepayment is cash that
    # left the household this year, exactly as the contributions it displaced
    # were. 0.0 unless a prepayment is dated this year (DP#32).
    required = (debt_service + ws.loan_prepayment_cash + spending_outflow
                + contributions)

    # epic #795 bite 3: ctx.after_tax_income is the PRE-credit after-tax
    # income the prologue now passes (the credit moved into the registered
    # tuition_credit rule, which writes the per-member tax reduction to ws).
    # Add the reduction back so YearResult.after_tax_income reports the
    # POST-credit figure byte-identical to the pre-refactor prologue output
    # (the characterization test pins it per year). 0.0 for a no-tuition
    # household, so the golden invariant is unchanged.
    ws.solvency_after_tax_income = (
        ctx.after_tax_income
        + ws.tuition_credit_applied_primary
        + ws.tuition_credit_applied_spouse
        # Issue #525: report the POST-credit figure for the declared credits
        # too (the `credits` rule runs between tuition_credit and solvency).
        # 0.0 for a no-credits household (the golden path, DP#32).
        + ws.credits_applied_primary
        + ws.credits_applied_spouse
        # Issue #796: the Quebec tax on private loan interest above the limit.
        - ws.qc_expense_limit_tax_primary
        - ws.qc_expense_limit_tax_spouse
        # Issue #1083: the s.20(1)(c) nondrawdown routing's saving is a tax
        # reduction on income already inside ``ctx.after_tax_income`` -- report
        # the POST-saving figure, exactly as the tuition credits above report
        # the POST-credit one. 0.0 for every household/phase the routing does
        # not reach (the golden invariant is untouched).
        + ws.sm_interest_nondrawdown_tax_saving
        # Issue #570: report the federal loss-routing saving as cash too.
        + ws.federal_non_capital_loss_nondrawdown_tax_saving)
    # The reported `living_costs` field stays the declared working-phase
    # budget (what the household declared); only the identity's `required`
    # uses `spending_outflow` (the retirement target in retirement years, or
    # the non-discretionary portion under a shock when a split was declared)
    # so the field's semantics don't drift. Issue #761: the spending figure
    # actually charged and the discretionary dollars compressed are stamped
    # separately so the identity is transparent (DP#32).
    ws.solvency_living_costs = ctx.living_costs
    ws.solvency_spending_outflow = spending_outflow
    ws.solvency_discretionary_compressed = discretionary_compressed
    ws.solvency_debt_service = debt_service
    ws.solvency_contributions = contributions

    shortfall = required - available
    home_cash = sum(ws.first_home_withdrawal.values())
    if shortfall > 0 and home_cash > 0:
        # Issue #711: the money withdrawn for a first home pays its price before any
        # reserve, credit or sale. It arrived this year at book value, so no gain.
        paid = min(shortfall, home_cash, purchase_outflow,
                   max(0.0, ws.new_nonreg_bal))
        ws.new_nonreg_bal -= paid
        ws.new_nonreg_acb -= paid
        shortfall -= paid
    if shortfall > 0 and ws.forced_withdrawal_reinvested > 0:
        # Issues #601 and #639: apply_rrif_minimum gave the forced RRIF and LIF
        # cash to the retirement spending target first, which `available` already
        # counts, and put the rest in non-reg. Only that rest is used here. It
        # pays what the year still owes, such as a mortgage payment, before any
        # reserve, credit or sale. It arrived this year at book value, so taking
        # it back realizes no gain. A property sale since then that cost more
        # than it brought in used some of it first. The account can also have
        # been below zero before the cash arrived, after such a sale of the home
        # or in an earlier year (#645). What is left of the shortfall goes to the
        # waterfall below.
        used_by_sale = max(0.0, -ws.sale_proceeds_invested)
        paid = min(shortfall,
                   max(0.0, ws.forced_withdrawal_reinvested - used_by_sale),
                   max(0.0, ws.new_nonreg_bal))
        ws.new_nonreg_bal -= paid
        ws.new_nonreg_acb -= paid
        ws.forced_withdrawal_reinvested -= paid
        ws.rrif_after_tax_to_spending += paid
        shortfall -= paid
    if shortfall <= 1e-9:
        return False

    # Issue #689: the undrawn ROOM left on the credit facility, AFTER this
    # year's interest capitalization above -- $0 whenever no line_of_credit
    # was declared (credit_facility_limit defaults to 0.0, DP#32) and
    # correctly shrinking in a later shock year if an earlier one already
    # drew part of it. A household that never declared this facility gets
    # a reported, honest $0 here -- and the report says so explicitly below
    # -- rather than a silently invented one.
    revolving_credit_available = max(
        0.0, ctx.config.credit_facility_limit - ws.new_credit_facility_balance)
    ws.solvency_credit_facility_unrepresentable = ctx.config.credit_facility_limit <= 0

    from liquidation_waterfall import LiquidationSource, identity_cost, run_waterfall

    sources = [
        # Issue #688: the reserve is drawn FIRST, and it is the POST-growth
        # sleeve (apply_emergency_reserve_growth already compounded it at its
        # own declared cash rate this year), not the Jan-1 balance.
        LiquidationSource('emergency_reserve', ws.new_emergency_reserve, identity_cost),
        LiquidationSource('revolving_credit', revolving_credit_available, identity_cost),
    ]

    result = run_waterfall(shortfall, sources)
    drawn = {step.source: step.gross_drawn for step in result.steps}
    _report_steps(ws, [
        {'source': step.source, 'gross_drawn': step.gross_drawn,
         'net_proceeds': step.net_proceeds, 'tax': step.tax,
         'realized_gain': step.realized_gain}
        for step in result.steps])
    # Issue #691: the couple's savings come next, taxed as a planned withdrawal.
    plan, _ = sell_for_cash(
        ws, ctx, result.remaining_shortfall if result.ruined else 0.0)

    ws.new_emergency_reserve = max(
        0.0, ws.new_emergency_reserve - drawn.get('emergency_reserve', 0.0))
    ws.emergency_reserve_months_covered = months_covered(
        ws.new_emergency_reserve,
        annual_living_costs=ctx.living_costs,
        annual_debt_service=debt_service,
    )

    # Issue #689: whatever the waterfall drew from the credit facility this
    # year is now DEBT -- added to the balance already carried forward (with
    # this year's interest) above. It compounds, at credit_facility_rate,
    # every subsequent year via the capitalization step at the top of this
    # rule, exactly like margin_heloc_interest does for the HELOC.
    ws.new_credit_facility_balance += drawn.get('revolving_credit', 0.0)

    # A sale can bring in less than the OAS it makes someone give back. The
    # household is short of that difference too.
    ws.solvency_shortfall = shortfall + _oas_not_replaced(plan)
    ws.solvency_covered = result.covered + cash_from(plan)
    ws.solvency_ruined = ws.solvency_shortfall - ws.solvency_covered > 1e-6
    return True
