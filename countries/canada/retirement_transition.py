#!/usr/bin/env python3
"""
Retirement Transition — per-member income stop + CPP/OAS onset + drawdown.

Issue #294: The projection had no retirement transition. Employment income grew
at salary_growth forever, CPP/OAS (cpp_monthly_estimated / oas) were never
consumed, and registered-account drawdown never started.

This module owns the *transition* arithmetic (DP#10: Canada-owned retirement
rules) as small pure functions (DP#3: same inputs → same outputs) so the core
engine (simulation.py / simulation_state.py) can stay jurisdiction-agnostic and
simply call into here.

Design (first increment):
  - retirement_age: a per-member input (default 65). At/after a member's
    retirement age (within the projection horizon) that member's employment
    income stops (no salary, no further salary growth).
  - CPP starts from the member's `cpp_monthly_estimated` × 12, age-adjusted for
    `cpp_start_age` (+0.7%/mo after 65, −0.6%/mo before 65, same factors as
    retirement.cpp_benefit). CPP only begins once the member has reached
    cpp_start_age.
  - OAS starts from the full annual OAS maximum (retirement.oas_annual_max),
    age-adjusted for `oas_defer_months` (+0.6%/mo deferral bonus), minus the
    15% clawback above retirement.oas_clawback_threshold. OAS only begins once
    the member has reached oas_start_age (= 65 + oas_defer_months/12, floored
    at 65).
  - Drawdown (issue #301): sized to the *shortfall* after other retirement
    income. The target is a NET spending level — either an absolute
    `retirement.spending_target` or `retirement.net_replacement_rate` (default
    0.65) × pre-retirement NET income — and CPP/OAS/pension/remaining employment
    income are netted off first. The remaining net need is grossed up for the
    drawdown's tax so the after-tax proceeds meet the target. Drawn per
    `retirement.drawdown_order`.

References:
    countries/canada/retirement.py — OAS/CPP/RRIF primitives (clawback, age factors)
    countries/canada/docs/GOVERNMENT_REFERENCES.md — OAS, CPP/QPP entries
"""

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, FrozenSet, List, Optional

from countries.canada.withdrawal_tax import Income, smallest_sale

if TYPE_CHECKING:
    from countries.canada.withdrawal_tax import CoupleTax

# Age-adjustment factors (mirror countries.canada.retirement constants so the
# transition stays consistent with the existing CPP primitives).
CPP_EARLY_START_PENALTY = 0.006   # 0.6% per month before 65 (max 36% at 60)
CPP_LATE_START_BONUS = 0.007      # 0.7% per month after 65 (max 42% at 70)
OAS_DEFER_BONUS = 0.006           # 0.6% per month of OAS deferral (max 36% at 70)

# Default per-member retirement age when the input omits it.
DEFAULT_RETIREMENT_AGE = 65

# Default fraction of pre-retirement NET income to target in retirement
# (issue #301). Retirees typically need ~50–70% of pre-retirement net income —
# savings, income tax, payroll deductions, the (paid-off) mortgage and child
# costs no longer recur. Configurable via retirement.net_replacement_rate; an
# absolute retirement.spending_target overrides it.
DEFAULT_NET_REPLACEMENT_RATE = 0.65


def member_age(birth_year: int, sim_year: int) -> int:
    """Age (in completed years) of a member during calendar year `sim_year`."""
    if not birth_year:
        return 0
    return sim_year - birth_year


def is_retired(birth_year: int, retirement_age: int, sim_year: int) -> bool:
    """True when the member has reached their retirement age by `sim_year`.

    A member with no birth_year (0) never retires within the projection — we
    cannot date the transition, so behavior stays identical to the pre-#294
    accumulation model (employment income continues).
    """
    if not birth_year:
        return False
    return member_age(birth_year, sim_year) >= retirement_age


def cpp_from_estimate(monthly_estimate: float, start_age: int,
                      claim_age: int) -> float:
    """Annual CPP from a member's monthly estimate, age-adjusted for start_age.

    The member's `cpp_monthly_estimated` is, by convention, the estimate *at 65*.
    Starting earlier reduces it (−0.6%/mo), later increases it (+0.7%/mo). CPP
    only flows once the member is at least `start_age`, so `claim_age` gates it.

    Args:
        monthly_estimate: cpp_monthly_estimated (estimate at 65).
        start_age: cpp_start_age (60–70).
        claim_age: member's current age this year.

    Returns:
        Annual CPP for this year (0 before the member reaches start_age).
    """
    if monthly_estimate <= 0 or claim_age < start_age:
        return 0.0
    annual_at_65 = monthly_estimate * 12
    start_age = max(60, min(70, start_age))
    if start_age < 65:
        months_early = (65 - start_age) * 12
        return annual_at_65 * (1 - months_early * CPP_EARLY_START_PENALTY)
    if start_age > 65:
        months_late = (start_age - 65) * 12
        return annual_at_65 * (1 + months_late * CPP_LATE_START_BONUS)
    return annual_at_65


def oas_gross(oas_annual_max: float, defer_months: int) -> float:
    """Gross annual OAS (before clawback), adjusted for deferral months."""
    if oas_annual_max <= 0:
        return 0.0
    defer_months = max(0, min(60, defer_months))  # cap deferral at 60 months (age 70)
    return oas_annual_max * (1 + defer_months * OAS_DEFER_BONUS)


def oas_after_clawback(oas_gross_amount: float, net_income: float,
                       clawback_threshold: float) -> float:
    """Net OAS after the 15% recovery tax (clawback) above the threshold."""
    if oas_gross_amount <= 0:
        return 0.0
    from countries.canada.retirement import oas_given_back
    return oas_gross_amount - oas_given_back(oas_gross_amount, net_income, clawback_threshold)


# ── Retirement spending target & drawdown gross-up (issue #301) ──────────────

def retirement_spending_target(pre_retirement_net_income: float,
                               net_replacement_rate: float = DEFAULT_NET_REPLACEMENT_RATE,
                               spending_target: Optional[float] = None) -> float:
    """Annual NET spending the retiree targets (issue #301).

    Either an absolute ``spending_target`` (takes precedence when set > 0) or
    ``net_replacement_rate`` × pre-retirement NET income. This replaces the old
    gross-income proxy, which sized drawdown to reproduce ~$450k gross working
    income in retirement (unrealistic — see #301).

    Args:
        pre_retirement_net_income: combined household net (after-tax) income in
            the working years.
        net_replacement_rate: fraction of pre-retirement net income to target.
        spending_target: absolute annual net spending; overrides the rate.

    Returns:
        Target annual net spending (>= 0).
    """
    if spending_target and spending_target > 0:
        return float(spending_target)
    return max(0.0, pre_retirement_net_income) * max(0.0, net_replacement_rate)


@dataclass
class MemberRetirementIncome:
    """Per-member government retirement income for one year."""
    cpp: float = 0.0
    oas: float = 0.0
    pension: float = 0.0
    retired: bool = False

    @property
    def total(self) -> float:
        return self.cpp + self.oas + self.pension


def member_retirement_income(member: Dict, sim_year: int,
                             oas_annual_max: float,
                             oas_clawback_threshold: float,
                             other_net_income: float = 0.0) -> MemberRetirementIncome:
    """Compute a member's CPP + OAS + pension for `sim_year`.

    Government benefits only flow once the member is retired (>= retirement_age)
    AND has reached the relevant claim age (cpp_start_age / oas_start_age).

    Args:
        member: family member dict (birth_year, cpp_*, oas_*, pension_*, retirement_age).
        sim_year: calendar year.
        oas_annual_max: full annual OAS max for the year (retirement.oas_annual_max).
        oas_clawback_threshold: OAS recovery-tax threshold for the year.
        other_net_income: the member's other net income used to size the OAS
            clawback (CPP + pension + drawdown attributed to this member).

    Returns:
        MemberRetirementIncome with cpp/oas/pension and the retired flag.
    """
    birth_year = member.get('birth_year', 0)
    retirement_age = member.get('retirement_age', DEFAULT_RETIREMENT_AGE)
    retired = is_retired(birth_year, retirement_age, sim_year)
    if not retired:
        return MemberRetirementIncome(retired=False)

    age = member_age(birth_year, sim_year)

    # DP#32 (#606): cpp_start_age / oas_start_age of 0 is a data bug (never a
    # legitimate claim age -- CPP/OAS claim ages run 60-70), not "unset". Only
    # a genuinely ABSENT key falls back to 65; an explicit erroneous 0 must
    # surface (cpp_from_estimate clamps it into [60,70] rather than silently
    # reading as "start at 65").
    cpp_start_age = member.get('cpp_start_age')
    cpp_start_age = 65 if cpp_start_age is None else cpp_start_age
    cpp = cpp_from_estimate(
        monthly_estimate=member.get('cpp_monthly_estimated', 0) or 0,
        start_age=cpp_start_age,
        claim_age=age,
    )

    oas_start_age = member.get('oas_start_age')
    oas_start_age = 65 if oas_start_age is None else oas_start_age
    defer_months = member.get('oas_defer_months', 0) or 0
    if age >= oas_start_age:
        gross = oas_gross(oas_annual_max, defer_months)
        oas_net = oas_after_clawback(
            gross,
            net_income=other_net_income + cpp,
            clawback_threshold=oas_clawback_threshold,
        )
    else:
        oas_net = 0.0

    pension = member.get('pension_income_annual', 0) or 0

    return MemberRetirementIncome(cpp=cpp, oas=oas_net, pension=pension, retired=True)


# ── Drawdown ─────────────────────────────────────────────────────────────────

# Map a drawdown_order token to the jurisdiction_state['canada'] balance keys it
# draws from. Each token may span multiple accounts (e.g. both spouses' TFSA).
# 'rrsp_bracket_fill' (issue #618) draws the SAME accounts as 'rrsp' but is
# capped each year at what is left of its owner's `bracket_room`
# (see plan_drawdown_net) instead of drawing without limit.
_DRAWDOWN_SOURCES: Dict[str, List[str]] = {
    'tfsa': ['tfsa_primary_balance', 'tfsa_spouse_balance'],
    'non_reg': ['non_reg_balance'],          # special-cased (top-level on SimState)
    'rrsp': ['rrsp_balance', 'spousal_rrsp_balance', 'spouse_rrsp_balance'],
    'rrsp_bracket_fill': ['rrsp_balance', 'spousal_rrsp_balance', 'spouse_rrsp_balance'],
    'lif': ['lif_balance', 'lif_spouse_balance'],
    'lira': ['lira_balance'],
    'fhsa': ['fhsa_balance', 'fhsa_spouse_balance'],
}

# How each account's money is taxed (see ``plan_drawdown_net``).
_RRSP_KEYS = frozenset({'rrsp_balance', 'spousal_rrsp_balance', 'spouse_rrsp_balance'})
_LOCKED_IN_KEYS = frozenset({'lif_balance', 'lif_spouse_balance', 'lira_balance'})
_FHSA_KEYS = frozenset({'fhsa_balance', 'fhsa_spouse_balance'})

# Tokens whose draw this year is capped to each owner's `bracket_room`
# (issue #618 bracket-filling drawdown order).
_BRACKET_CAPPED_SOURCES = {'rrsp_bracket_fill'}

# Issue #1002: the 'lif' token's discretionary gross draw is capped at the LIF
# statutory maximum-withdrawal ceiling for the year (the annual cap on TOTAL LIF
# withdrawals, less the forced minimum already taken -- passed in as
# `lif_max_withdrawal`). A statutory per-jurisdiction cap (DP#10:
# locked_in_account.py owns LIF rules); the forced-minimum path already enforces
# it on its own slice, this caps the DISCRETIONARY slice so the two together
# cannot over-draw the LIF.
_LIF_CAPPED_SOURCES = {'lif'}

# Issue #363 PR 4: which spouse a taxable balance key is attributed to when the
# draw is split across the two spouses' SEPARATE bracket sets (Canada has no
# joint filing). Each key's taxable slice is then priced against — and claws
# back OAS from — that owner alone. The primary's own RRSP is the primary's; the
# spousal RRSP (contributed by the primary, but withdrawn by and taxed to the
# annuitant spouse) and the spouse's own RRSP are the spouse's — the same
# primary/spouse attribution ``apply_retirement_drawdown`` already books into
# ``spend_draw_primary_rrsp`` / ``spend_draw_spouse_rrsp``. The household's
# single non-registered / LIF / LIRA balances are not tracked per member, so
# they are attributed to the primary (the representative holder). A TFSA is
# tax-free, so its owner is immaterial. So is an FHSA's, unless the caller asks
# for its tax (``fhsa_taxable``, #691). When the planner gets
# only one person's income, every account is taxed to them and this map isn't read.
_KEY_OWNER: Dict[str, str] = {
    'rrsp_balance': 'primary',
    'spousal_rrsp_balance': 'spouse',
    'spouse_rrsp_balance': 'spouse',
    'non_reg_balance': 'primary',
    'lif_balance': 'primary',
    'lif_spouse_balance': 'spouse',
    'lira_balance': 'primary',
    'fhsa_balance': 'primary',
    'fhsa_spouse_balance': 'spouse',
}


# ── Named drawdown-order candidates (issue #618) ────────────────────────────
# The optimizer's search dimension: each entry is a full withdrawal PRIORITY
# ORDER (not a single account), matching the shape `plan_drawdown_net`
# already consumes. 'tfsa_first' matches the pre-#618 hardcoded default
# (simulation.py) so re-running with this candidate reproduces today's
# baseline exactly.
DRAWDOWN_ORDER_CANDIDATES: List[Dict] = [
    {
        'id': 'tfsa_first',
        'label': 'TFSA-first (spend tax-free, preserve registered)',
        'order': ['tfsa', 'non_reg', 'rrsp', 'lif', 'lira'],
    },
    {
        'id': 'rrsp_meltdown',
        'label': 'RRSP-meltdown (spend registered first, preserve TFSA)',
        'order': ['rrsp', 'lif', 'lira', 'non_reg', 'tfsa'],
    },
    {
        'id': 'non_reg_first',
        'label': 'Non-registered-first (realize taxable investments first)',
        'order': ['non_reg', 'rrsp', 'lif', 'lira', 'tfsa'],
    },
    {
        'id': 'bracket_fill',
        'label': 'Bracket-filling (draw registered up to a target bracket, '
                 'then TFSA)',
        'order': ['rrsp_bracket_fill', 'tfsa', 'non_reg', 'rrsp', 'lif', 'lira'],
    },
]


@dataclass
class DrawdownResult:
    """Outcome of a one-year drawdown across registered/non-reg accounts."""
    total_withdrawn: float = 0.0
    taxable_withdrawn: float = 0.0      # portion taxable as ordinary income
    # Net (after-tax) dollars actually delivered toward the requested net
    # need. Equals the net need unless account balances ran out first (then
    # it is the amount actually deliverable, < net need).
    net_delivered: float = 0.0
    # Issue #363 PR 2: the OAS 15% recovery tax (clawback) the caller still has
    # to book: the year's, less what it had already booked (#691). The draw is
    # grossed up to REPLACE it, so ``net_delivered`` (after-income-tax proceeds)
    # already includes this amount and ``net_delivered - oas_clawback`` is the true spendable net.
    # The caller books it as reduced OAS income (single-count: the extra gross
    # drawn to cover it cancels against the OAS reduction in the cash-flow
    # identity). 0.0 when no OAS/threshold is supplied (clawback disabled).
    oas_clawback: float = 0.0
    # Issue #691: the same recovery tax for each owner, keyed like
    # ``taxable_by_owner``. A second draw needs each adult's own amount.
    oas_clawback_by_owner: Dict[str, float] = None
    # Issue #754: the realized capital gain (proceeds - ACB, at 100%) crystallized
    # by disposing of non-registered assets this draw -- ``gross_non_reg_drawn x
    # gain_frac``, where ``gain_frac`` is the accrued-gain fraction of the pot at
    # the moment of the draw. This is the RAW gain, BEFORE the capital-gains
    # inclusion; ``taxable_withdrawn`` already carries ``cg_inclusion`` x this
    # amount as the ordinary-income slice the draw is taxed on. Surfaced so
    # year-end consumers (the AMT assessment #710, ITA s.127.52(1)(d) reads the
    # gain at 100% inclusion) have a real realized-gain base to read rather than
    # re-deriving it from the bundled taxable total. 0.0 for a draw that touches
    # no non-reg, or a non-reg pot sitting at/below its ACB (gain_frac floored 0).
    realized_capital_gain: float = 0.0
    # Issue #691: the realized loss (negative, at 100%) of a pot sold below its
    # ACB. It lowers no tax here. A pot sells at one gain fraction, so a draw
    # reports a gain or a loss, never both.
    realized_capital_loss: float = 0.0
    # Issue #691: the income tax on each balance key's draw. The OAS recovery
    # tax is not in it: ``oas_clawback`` depends on the whole draw.
    tax_by_balance: Dict[str, float] = None
    # Per-balance-key deltas to apply (negative = reduce balance).
    balance_deltas: Dict[str, float] = None
    # Issue #140: the includable dollars of this draw's non-reg taxable slice
    # that the capital-loss carry-forward pool SHELTERED (delivered tax-free
    # as the lead slice). The caller folds it into the year's pool
    # bookkeeping (the `capital_loss` rule nets it against the pool before
    # settling, so the sheltered slice is consumed exactly once). 0.0 when no
    # offset was supplied or the draw touched no non-reg.
    cg_loss_offset_used: float = 0.0
    # Issue #363 PR 4: the taxable draw of each adult, under the names that the caller
    # gave in ``incomes``. Its values sum to ``taxable_withdrawn``.
    taxable_by_owner: Dict[str, float] = None
    # The same amounts by kind of income, for the tax of a later sale in the year.
    income_added: Dict[str, Income] = None

    def __post_init__(self):
        if self.income_added is None:
            self.income_added = {}
        if self.balance_deltas is None:
            self.balance_deltas = {}
        if self.taxable_by_owner is None:
            self.taxable_by_owner = {}
        if self.tax_by_balance is None:
            self.tax_by_balance = {}
        if self.oas_clawback_by_owner is None:
            self.oas_clawback_by_owner = {}


def _sale_steps(drawdown_order: List[str], canada: Dict, non_reg_balance: float,
                bracket_room: Dict[str, float], lif_max_withdrawal: Optional[float],
                owner_of) -> List[tuple]:
    """The accounts in the order they are sold: ``(balance key, owner, the most to sell)``.

    None of these limits depends on the tax, so a sale of a given total always comes from
    the same accounts. An order can name an account twice, first with a limit: the second
    time, the rest of it can be sold."""
    left = {key: canada.get(key, 0) or 0 for keys in _DRAWDOWN_SOURCES.values() for key in keys}
    left['non_reg_balance'] = non_reg_balance
    steps = []
    for token in drawdown_order:
        room = dict(bracket_room) if token in _BRACKET_CAPPED_SOURCES else {}
        # Issue #1002: one yearly maximum for all the couple's LIFs. None is no maximum, and
        # 0.0 is a maximum of nothing.
        lif_left = lif_max_withdrawal if token in _LIF_CAPPED_SOURCES else None
        for key in _DRAWDOWN_SOURCES.get(token, ()):
            owner = owner_of(key)
            most = left[key]
            if owner in room:
                most = min(most, room[owner])
            if lif_left is not None:
                most = min(most, lif_left)
            if most <= 0:
                continue
            steps.append((key, owner, most))
            left[key] -= most
            if owner in room:
                room[owner] -= most
            if lif_left is not None:
                lif_left -= most
    return steps


def plan_drawdown_net(net_need: float, drawdown_order: List[str], canada: Dict,
                      non_reg_balance: float, non_reg_acb: float,
                      couple_tax: 'CoupleTax', incomes: Dict[str, 'Income'], *,
                      cg_inclusion: float = 0.5,
                      bracket_room: Optional[Dict[str, float]] = None,
                      oas_booked: Optional[Dict[str, float]] = None,
                      lif_max_withdrawal: Optional[float] = None,
                      cg_loss_offset: float = 0.0,
                      fhsa_taxable: bool = False,
                      rrif_owners: FrozenSet[str] = frozenset()) -> DrawdownResult:
    """What to sell to have ``net_need`` more to spend, once the tax is paid.

    The accounts are sold in ``drawdown_order``. The cost of a sale is the couple's tax for
    the year with it, less their tax without it (``couple_tax``), and the OAS it makes them
    give back. The sale is the smallest one that leaves ``net_need``. When the accounts
    can't, everything the order allows is sold.

    ``net_delivered`` is what is left after income tax. It includes ``oas_clawback``, which
    the caller still has to take off the OAS it receives, so ``net_delivered -
    oas_clawback`` is what can be spent.

    Args:
        net_need: the amount to have left (>= 0).
        drawdown_order: ordered source tokens. ``'rrsp_bracket_fill'`` sells RRSP money up
            to its owner's ``bracket_room`` (#618). What is still needed comes from the
            next tokens.
        canada: the balances (read-only). It has no ``fhsa_spouse_balance`` or
            ``lif_spouse_balance``: a caller that sells the second adult's FHSA or LIF adds
            that key.
        non_reg_balance: the non-registered balance.
        non_reg_acb: its cost. A pot below cost makes no taxable gain.
        couple_tax: the year's tax, from each adult's income. See ``withdrawal_tax``.
        incomes: each adult's income before this sale, with their full OAS. A second sale
            in the year starts from the income that the first one left. One key only, of
            any name, means that every account is taxed to that person.
        cg_inclusion: the taxable part of a gain.
        bracket_room: what each adult can still sell under ``'rrsp_bracket_fill'``. An
            adult who isn't in it has no limit.
        oas_booked: the OAS recovery that the year already booked for each adult. Only the
            rest is replaced and returned. So a sale also pays for the OAS that a pension
            alone takes back, when nothing has booked it (#329).
        lif_max_withdrawal: what can still leave the LIFs this year (#1002). None is no
            maximum.
        cg_loss_offset: the taxable gain that past losses can shelter (#140). It covers the
            first gains of the sale, which then add no income.
        fhsa_taxable: True taxes FHSA money as its owner's income, as the law does when it
            doesn't buy a first home. The planned withdrawal still says False (#598).
        rrif_owners: whose RRSP is a RRIF by now.
    """
    if net_need <= 0:
        return DrawdownResult()
    gain_frac = ((non_reg_balance - non_reg_acb) / non_reg_balance
                 if non_reg_balance > 0 else 0.0)
    loss_frac = min(0.0, gain_frac)
    gain_frac = max(0.0, min(1.0, gain_frac))
    booked = oas_booked or {}
    # A TFSA has no owner here, because it isn't taxed.
    anyone = 'primary' if 'primary' in incomes else next(iter(incomes))

    def owner_of(key):
        return anyone if len(incomes) == 1 else _KEY_OWNER.get(key, anyone)

    def income_kind(key, owner):
        """How ``key``'s money is taxed: a kind of ``Income``, or None."""
        if key in _RRSP_KEYS:
            # The account's own adult decides, even when the other one is taxed (one retiree).
            return 'rrif_or_lif' if _KEY_OWNER.get(key, owner) in rrif_owners else 'rrsp'
        if key in _LOCKED_IN_KEYS:
            return 'rrif_or_lif'
        if key in _FHSA_KEYS:
            return 'other' if fhsa_taxable else None
        return 'taxable_gains' if key == 'non_reg_balance' else None

    steps = _sale_steps(drawdown_order, canada, non_reg_balance, bracket_room or {},
                        lif_max_withdrawal, owner_of)
    capacity = sum(most for _, _, most in steps)

    def sell(total):
        """``(key, owner, sold, kind, taxable, sheltered)`` for each account that a sale of
        ``total`` reaches."""
        if total >= capacity > 0:
            total = math.inf  # Empties each account exactly, with no rounding left in the last.
        for key, owner, most in steps:
            if total <= 0:
                return
            sold = min(total, most)
            total -= sold
            kind = income_kind(key, owner)
            taxable, sheltered = (sold, 0.0) if kind else (0.0, 0.0)
            if kind == 'taxable_gains':
                gain = sold * gain_frac * cg_inclusion
                sheltered = min(gain, max(0.0, cg_loss_offset))
                taxable = gain - sheltered
            yield key, owner, sold, kind, taxable, sheltered

    def owed(after):
        """The income tax and, by adult, the OAS given back that isn't booked yet."""
        taxes = couple_tax(after)
        return (sum(tax.income_tax for tax in taxes.values()),
                {who: max(0.0, tax.oas_given_back - (booked[who] if who in booked else 0.0))
                 for who, tax in taxes.items()})

    tax_without, _ = owed(incomes)

    def cash(total):
        after = dict(incomes)
        for _key, owner, _sold, kind, taxable, _sheltered in sell(total):
            if taxable > 0:
                after[owner] = after[owner].plus(kind, taxable)
        tax, oas = owed(after)
        return total - (tax - tax_without) - sum(oas.values())

    total, enough = smallest_sale(net_need, capacity, cash,
                                  couple_tax.most_cash_per_dollar, couple_tax.year)

    result = DrawdownResult(taxable_by_owner={who: 0.0 for who in incomes})
    after, tax_so_far, oas = dict(incomes), *owed(incomes)
    for key, owner, sold, kind, taxable, sheltered in sell(total):
        result.total_withdrawn += sold
        result.balance_deltas[key] = result.balance_deltas.get(key, 0.0) - sold
        result.cg_loss_offset_used += sheltered
        if key == 'non_reg_balance':
            # The whole gain or loss, which the minimum tax reads (#754).
            result.realized_capital_gain += sold * gain_frac
            result.realized_capital_loss += sold * loss_frac
        if taxable > 0:
            after[owner] = after[owner].plus(kind, taxable)
            result.taxable_withdrawn += taxable
            result.taxable_by_owner[owner] += taxable
            result.income_added[owner] = result.income_added.get(owner, Income()).plus(kind, taxable)
            tax, oas = owed(after)
            result.tax_by_balance[key] = result.tax_by_balance.get(key, 0.0) + tax - tax_so_far
            tax_so_far = tax
        else:
            result.tax_by_balance.setdefault(key, 0.0)
    result.oas_clawback_by_owner = {who: amount for who, amount in oas.items()
                                    if incomes[who].oas > 0}
    result.oas_clawback = sum(result.oas_clawback_by_owner.values())
    result.net_delivered = (net_need + result.oas_clawback if enough
                            else result.total_withdrawn - (tax_so_far - tax_without))
    return result


@dataclass
class SmUnwindResult:
    """Outcome of unwinding a slice of the Smith-Manoeuvre sleeve in a
    liquidate-to-target decumulation year (issue #1017).

    The SM sleeve is a leveraged non-reg portfolio: selling it realizes a
    capital gain (taxed), the proceeds repay the readvanceable HELOC that
    financed it, and the NET (after tax + HELOC repayment) funds the spending
    shortfall the ordinary financial drawdown could not cover. Money-conserving:
    ``net_delivered == gross_sold - tax - heloc_repaid``.
    """
    gross_sold: float = 0.0          # SM portfolio proceeds (FMV sold)
    tax: float = 0.0                 # capital-gains income tax on the realized gain
    heloc_repaid: float = 0.0        # SM HELOC principal repaid from the proceeds
    net_delivered: float = 0.0       # proceeds - tax - heloc_repaid (to spending)
    realized_gain: float = 0.0       # pre-inclusion realized gain (proceeds - ACB)


def price_sm_unwind(net_need: float, sm_fmv: float, sm_acb: float,
                     sm_heloc: float, brackets: Optional[List[Dict]],
                     other_income: float, inclusion_rate: float = 0.5,
                     flat_rate: float = 0.40) -> SmUnwindResult:
    """Price selling a slice of the SM sleeve to deliver ``net_need`` after
    capital-gains tax and a PROPORTIONAL repayment of the SM HELOC (issue #1017).

    The HELOC is repaid in proportion to the fraction of the sleeve sold: sell
    fraction ``f = gross_sold / sm_fmv`` of the portfolio, repay ``f * sm_heloc``
    of the loan. This couples the asset and its financing so both drain to zero
    together as the sleeve is unwound -- the leveraged position is closed out,
    not left as $520k of debt riding to death against a sold asset (DP#18:
    the overlay's money flow must conserve, and the HELOC principal the sale
    retires is a real liability reduction, not a free default).

    The capital gain (``gross_sold * gain_frac``, where ``gain_frac`` is the
    sleeve's accrued-gain fraction) is included at ``inclusion_rate`` and priced
    at its REAL marginal cost through the progressive ``brackets``, stacking on
    ``other_income`` (the household's already-recognized taxable income this
    year -- the discretionary drawdown + forced RRIF + CPP/pension). Solved by
    binary search because the progressive tax makes ``net(gross)`` non-linear;
    ``net(gross)`` is monotonic increasing so the search is well-posed.

    Money conservation: ``net_delivered = gross_sold - tax - heloc_repaid``.
    If selling the WHOLE sleeve still cannot deliver ``net_need`` (the sleeve is
    too small, or underwater with ``sm_heloc > sm_fmv``), the whole sleeve is
    sold and ``net_delivered`` is whatever remains (possibly 0) -- a loud,
    honest shortfall, not a fabricated fill (DP#32).

    Args:
        net_need: the after-tax NET dollars the decumulation still needs after
            the ordinary financial drawdown exhausted every drawable account.
        sm_fmv: SM portfolio fair market value (the ``sm_investment_balance``
            sleeve).
        sm_acb: SM portfolio adjusted cost base (``sm_investment_cost_basis``).
        sm_heloc: the SM readvance line debt financing the sleeve.
        brackets: combined federal+provincial brackets (progressive pricing).
        other_income: taxable income the SM gain stacks on top of.
        inclusion_rate: capital-gains inclusion (default 0.5).
        flat_rate: deprecated flat fallback when no brackets.

    Returns:
        SmUnwindResult. All zero when ``net_need <= 0`` or ``sm_fmv <= 0``
        (no shortfall, or no sleeve to unwind) -- inert (DP#32).
    """
    if net_need <= 0.0 or sm_fmv <= 0.0:
        return SmUnwindResult()
    gain_frac = ((sm_fmv - sm_acb) / sm_fmv) if sm_fmv > 0 else 0.0
    gain_frac = max(0.0, gain_frac)
    # Proportional HELOC repayment: selling fraction f of the sleeve retires
    # f * sm_heloc of the loan. Capped at the proceeds (you cannot repay more
    # debt than the sale raised -- the underwater case sm_heloc > sm_fmv).
    heloc_frac = (sm_heloc / sm_fmv) if sm_fmv > 0 else 0.0

    def _net_of_gross(gross: float):
        """Returns (net_delivered, tax) for selling ``gross`` of the sleeve."""
        taxable_gain = gross * gain_frac * inclusion_rate
        if brackets:
            from tax_calculator import tax_on_income
            tax = (tax_on_income(other_income + taxable_gain, brackets)
                    - tax_on_income(other_income, brackets))
        else:
            tax = taxable_gain * max(0.0, min(0.95, flat_rate))
        heloc_repaid = min(gross * heloc_frac, max(0.0, gross - tax))
        return gross - tax - heloc_repaid, tax, heloc_repaid

    full_net, full_tax, full_heloc = _net_of_gross(sm_fmv)
    if full_net <= net_need or full_net <= 0.0:
        # The whole sleeve cannot deliver the need (or delivers nothing):
        # sell it all, take the honest residual. realized_gain at full sale.
        gross = sm_fmv
        net, tax, heloc_repaid = full_net, full_tax, full_heloc
    else:
        # Binary-search the gross that delivers exactly net_need. net(gross) is
        # monotonic increasing (each extra dollar sold adds (1 - heloc_frac)
        # less its marginal tax, both >= 0), so the search is well-posed.
        lo, hi = 0.0, sm_fmv
        for _ in range(64):
            mid = 0.5 * (lo + hi)
            n, _, _ = _net_of_gross(mid)
            if n < net_need:
                lo = mid
            else:
                hi = mid
        gross = 0.5 * (lo + hi)
        net, tax, heloc_repaid = _net_of_gross(gross)

    realized_gain = gross * gain_frac
    return SmUnwindResult(
        gross_sold=gross,
        tax=max(0.0, tax),
        heloc_repaid=heloc_repaid,
        net_delivered=max(0.0, net),
        realized_gain=realized_gain,
    )
