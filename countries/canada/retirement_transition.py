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
    cpp_start_age. A pension already paid (`cpp_monthly_paid`) is never adjusted (#826).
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

from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional

# Age-adjustment factors (mirror countries.canada.retirement constants so the
# transition stays consistent with the existing CPP primitives).
CPP_EARLY_START_PENALTY = 0.006   # 0.6% per month before 65 (max 36% at 60)
CPP_LATE_START_BONUS = 0.007      # 0.7% per month after 65 (max 42% at 70)
OAS_DEFER_BONUS = 0.006           # 0.6% per month of OAS deferral (max 36% at 70)

# Default per-member retirement age when the input omits it.
DEFAULT_RETIREMENT_AGE = 65

# OAS 15% recovery-tax (clawback) rate above the annual threshold — the
# statutory rate mirrored from countries.canada.retirement.OAS_CLAWBACK_RATE so
# the drawdown fold-in (issue #363 PR 2) and the standalone clawback primitive
# stay one number.
OAS_RECOVERY_RATE = 0.15

# Bounds for the OAS-clawback drawdown fixpoint (issue #363 PR 2). The draw
# raises income, income claws back OAS, the clawed OAS raises the net the draw
# must deliver, which raises the draw. The map
#     C -> clawback(other_taxable + oas_gross + taxable_draw(net_need + C))
# is a CONTRACTION for statutory brackets: its Lipschitz constant is
# ``OAS_RECOVERY_RATE x d(taxable_draw)/d(net_target)`` = ``0.15 / (1 - rate)``
# at the margin, which is <= 0.15 / (1 - 0.5331) ~= 0.32 < 1 for the top
# combined federal+provincial rate, and is exactly FLAT (Lipschitz 0) both
# below the threshold and once OAS is fully clawed back (the ``min``/``max``
# saturate). A contraction on the bounded interval ``[0, oas_gross]`` has a
# UNIQUE fixed point and converges geometrically, so a fixed iteration cap
# reaches it deterministically; ``_CLAWBACK_TOL`` makes the result independent
# of the cap once converged (the function stays pure — DP#26). Non-convergence
# within the cap is a hard error, never a silently under-resolved draw
# (AGENTS.md: prefer the loud failure over a plausible wrong number).
_MAX_CLAWBACK_ITERS = 64
_CLAWBACK_TOL = 1e-7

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
                       clawback_threshold: float,
                       recovery_rate: float = 0.15) -> float:
    """Net OAS after the 15% recovery tax (clawback) above the threshold."""
    if oas_gross_amount <= 0:
        return 0.0
    if net_income <= clawback_threshold:
        return oas_gross_amount
    excess = net_income - clawback_threshold
    clawback = min(oas_gross_amount, excess * recovery_rate)
    return oas_gross_amount - clawback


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


def cpp_of_year(member: Dict, sim_year: int) -> float:
    """The member's CPP or QPP for `sim_year`: what is already paid, or an estimate.

    ``cpp_monthly_paid`` is received since ``cpp_paid_since``, so the start age is already in
    it. ``cpp_monthly_estimated`` is an estimate at 65, which ``cpp_start_age`` adjusts.
    """
    if 'cpp_monthly_paid' in member:
        if 'cpp_monthly_estimated' in member:
            raise ValueError(
                f"{member.get('role', 'a member')} has a CPP/QPP pension already paid and an "
                "estimate at 65: only one can apply")
        started = sim_year >= date.fromisoformat(member['cpp_paid_since']).year
        return 12 * member['cpp_monthly_paid'] if started else 0.0
    # DP#32 (#606): cpp_start_age of 0 is a data bug (claim ages run 60-70), not "unset".
    # Only a genuinely ABSENT key falls back to 65; cpp_from_estimate clamps the rest.
    cpp_start_age = member.get('cpp_start_age')
    return cpp_from_estimate(
        monthly_estimate=member.get('cpp_monthly_estimated', 0) or 0,
        start_age=65 if cpp_start_age is None else cpp_start_age,
        claim_age=member_age(member.get('birth_year', 0), sim_year),
    )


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

    cpp = cpp_of_year(member, sim_year)

    # DP#32 (#606): only an ABSENT oas_start_age falls back to 65, never a 0.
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
# capped each year at the household's remaining headroom to `bracket_target`
# (see plan_drawdown_net) instead of drawing without limit.
_DRAWDOWN_SOURCES: Dict[str, List[str]] = {
    'tfsa': ['tfsa_primary_balance', 'tfsa_spouse_balance'],
    'non_reg': ['non_reg_balance'],          # special-cased (top-level on SimState)
    'rrsp': ['rrsp_balance', 'spousal_rrsp_balance', 'spouse_rrsp_balance'],
    'rrsp_bracket_fill': ['rrsp_balance', 'spousal_rrsp_balance', 'spouse_rrsp_balance'],
    'lif': ['lif_balance'],
    'lira': ['lira_balance'],
    'fhsa': ['fhsa_balance', 'fhsa_spouse_balance'],
}

# Accounts whose withdrawals are taxable as ordinary income (RRSP/RRIF/LIF/LIRA).
_TAXABLE_SOURCES = {'rrsp', 'rrsp_bracket_fill', 'lif', 'lira'}

# Tokens whose combined draw this year is capped to the household's headroom
# below `bracket_target` (issue #618 bracket-filling drawdown order).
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
# for its tax (``fhsa_taxable``, #691). This map is only
# consulted in the per-member split mode; the pre-PR-4 single-schedule mode
# routes every key to one 'household' owner.
_KEY_OWNER: Dict[str, str] = {
    'rrsp_balance': 'primary',
    'spousal_rrsp_balance': 'spouse',
    'spouse_rrsp_balance': 'spouse',
    'non_reg_balance': 'primary',
    'lif_balance': 'primary',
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
    # to book: the year's, less what it had already booked (#691). The draw is grossed up to REPLACE it, so
    # ``net_delivered`` (after-income-tax proceeds) already includes this
    # amount and ``net_delivered - oas_clawback`` is the true spendable net.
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
    # Issue #363 PR 4: the taxable draw recognized against each spouse's OWN
    # bracket stack, keyed by owner ('primary'/'spouse' in the per-member split,
    # or a single 'household' owner in the pre-PR-4 single-schedule mode). The
    # wrapper reads it to compute each spouse's OAS clawback on that spouse's own
    # income. Its values sum to ``taxable_withdrawn``.
    taxable_by_owner: Dict[str, float] = None

    def __post_init__(self):
        if self.balance_deltas is None:
            self.balance_deltas = {}
        if self.taxable_by_owner is None:
            self.taxable_by_owner = {}
        if self.tax_by_balance is None:
            self.tax_by_balance = {}
        if self.oas_clawback_by_owner is None:
            self.oas_clawback_by_owner = {}


def _bracket_at(income: float, brackets: List[Dict]):
    """``(marginal_rate, ceiling)`` for the NEXT taxable dollar above ``income``.

    At an exact bracket boundary the *higher* bracket wins — the next dollar is
    taxed there — so a slice priced by walking these tuples reproduces
    ``tax_calculator.tax_on_income`` to the cent (the same convention that
    function integrates under). The top (unbounded) bracket returns an infinite
    ceiling.
    """
    for b in brackets[:-1]:
        upper = b['max'] if b['max'] else float('inf')
        if income < upper:
            return b['rate'], upper
    # Top bracket: a falsy `max` is the CRA unbounded ceiling (float('inf')),
    # so income at or above every finite boundary falls here.
    last = brackets[-1]
    return last['rate'], (last['max'] if last['max'] else float('inf'))


def _price_source_draw(running_income: float, inclusion: float,
                       net_target: float, max_gross: float,
                       brackets: Optional[List[Dict]],
                       flat_rate: float,
                       cg_loss_offset: float = 0.0):
    """Gross to withdraw from one source to deliver up to ``net_target`` net.

    ``inclusion`` is the fraction of each gross dollar that is *taxable income*:
    ``1.0`` for RRSP/RRIF/LIF/LIRA, ``gain_frac·cg_inclusion`` for non-reg,
    ``0.0`` for a TFSA or an untaxed FHSA. ``running_income`` is the taxable income the draw
    stacks on top of (household CPP/pension plus whatever taxable draw has
    already been recognized this year).

    With ``brackets`` (issue #363) each taxable dollar is priced at its REAL
    marginal cost as it climbs the table: the incremental tax on a slice is
    ``tax_on_income(running_income + slice) − tax_on_income(running_income)``,
    solved per-source by the closed-form bracket walk below (the same
    bracket-fill shape as ``tax_calculator.deduction_value``). Without
    ``brackets`` it falls back to the deprecated single flat ``flat_rate`` —
    #579's residual, kept so the signature stays additive.

    Issue #140: ``cg_loss_offset`` is the includable dollars of this source's
    taxable slice the capital-loss carry-forward pool can SHELTER. The first
    ``cg_loss_offset`` includable dollars are delivered TAX-FREE (a 1:1 lead
    slice — the loss was already realized and carried; sheltering it here is
    the pool's cash value), and the remainder is priced normally on the SAME
    ``running_income`` (the sheltered slice adds no taxable income, so it
    neither re-brackets nor claws back OAS). 0.0 (the default) preserves the
    pre-#140 pricing byte-for-byte. Only the non-registered source supplies
    an offset: a capital loss shelters capital gains, never ordinary RRSP/
    RRIF income.

    Returns ``(gross_drawn, net_delivered)`` with ``gross_drawn ≤ max_gross``
    and ``net_delivered ≤ net_target``.
    """
    if net_target <= 0 or max_gross <= 0:
        return 0.0, 0.0
    offset = max(0.0, cg_loss_offset)
    if offset <= 0.0 or inclusion <= 0.0:
        return _price_source_draw_taxed(running_income, inclusion, net_target,
                                        max_gross, brackets, flat_rate)
    # Lead tax-free slice (#140): ``offset / inclusion`` gross dollars
    # deliver their net tax-free. The sheltered slice adds nothing to
    # ``running_income`` -- the caller must likewise keep it out of the
    # recognized taxable total (see _draw_sources_to_net).
    gross_free = min(offset / inclusion, max_gross)
    if net_target <= gross_free:
        return net_target, net_target
    gross_taxed, net_taxed = _price_source_draw_taxed(
        running_income, inclusion, net_target - gross_free,
        max_gross - gross_free, brackets, flat_rate)
    return gross_free + gross_taxed, gross_free + net_taxed


def _price_source_draw_taxed(running_income: float, inclusion: float,
                             net_target: float, max_gross: float,
                             brackets: Optional[List[Dict]],
                             flat_rate: float):
    """The pre-#140 pricing body: every includable dollar is taxable.
    Verbatim move of ``_price_source_draw``'s body (issue #140 split the
    capital-loss-sheltered lead slice out); byte-identical when the offset
    is absent."""
    if net_target <= 0 or max_gross <= 0:
        return 0.0, 0.0
    if inclusion <= 0.0:
        # Tax-free: $1 gross delivers $1 net.
        gross = min(net_target, max_gross)
        return gross, gross
    if not brackets:
        # Deprecated flat fallback (#579): one rate for the whole draw.
        rate = max(0.0, min(0.95, flat_rate))
        net_per = max(0.01, 1.0 - inclusion * rate)
        gross = min(net_target / net_per, max_gross)
        return gross, gross * net_per
    # Progressive re-bracketing (#363): walk the brackets, pricing each taxable
    # slice at the marginal rate of the income band it actually lands in.
    gross = 0.0
    net_done = 0.0
    income = running_income
    while net_done < net_target and gross < max_gross:
        rate, ceiling = _bracket_at(income, brackets)
        rate = max(0.0, min(0.95, rate))
        net_per = max(0.01, 1.0 - inclusion * rate)
        # Gross that lifts taxable income to this bracket's ceiling.
        if ceiling == float('inf'):
            gross_to_ceiling = float('inf')
        else:
            gross_to_ceiling = (ceiling - income) / inclusion
        gross_cap = min(gross_to_ceiling, max_gross - gross)
        net_cap = gross_cap * net_per
        if net_target - net_done <= net_cap:
            gross += (net_target - net_done) / net_per
            net_done = net_target
            break
        gross += gross_cap
        net_done += net_cap
        income += gross_cap * inclusion
        # Loop guard (gross < max_gross) handles balance exhaustion; when the
        # last slice fills max_gross the while-condition ends the walk.
    return gross, net_done


def _draw_sources_to_net(net_target: float, drawdown_order: List[str],
                         canada: Dict, non_reg_balance: float,
                         flat_rate: float, gain_frac: float, cg_inclusion: float,
                         brackets: Optional[List[Dict]],
                         owner_specs: Dict[str, Dict],
                         owner_of,
                         lif_max_withdrawal: Optional[float] = None,
                         cg_loss_offset: float = 0.0,
                         loss_frac: float = 0.0,
                         fhsa_taxable: bool = False) -> DrawdownResult:
    """Fill ``net_target`` (after-income-tax) account by account — the pure
    per-source waterfall extracted from ``plan_drawdown_net`` so the OAS-clawback
    fixpoint can re-drive it with a grossed-up target (issue #363 PR 2). Returns
    a fresh ``DrawdownResult`` with no clawback term; the wrapper owns that.

    Issue #363 PR 4: the taxable draw is split across the spouses' SEPARATE
    bracket stacks. ``owner_specs`` maps each owner key ('primary'/'spouse', or a
    single 'household' owner in the pre-PR-4 single-schedule mode) to its
    immutable ``other_taxable_income`` / ``bracket_target`` / ``bracket_fill_base``;
    ``owner_of(balance_key)`` returns the owner a taxable balance is attributed
    to. Each owner carries its OWN running taxable income (seeded from its other
    income, grown as its own slices are recognized) so a slice re-brackets
    against that spouse's income alone — never the couple's combined stack. The
    per-owner recognized taxable is returned in ``result.taxable_by_owner`` for
    the wrapper's per-spouse OAS-clawback fold.
    """
    result = DrawdownResult()
    remaining = net_target
    # Issue #140: the capital-loss carry-forward offset shelters ONLY the
    # non-reg source's taxable slice (a capital loss shelters capital gains,
    # never ordinary RRSP/RRIF income). Tracked here so the sheltered slice
    # is excluded from the recognized taxable income and reported on the
    # result (``cg_loss_offset_used``) for the `capital_loss` rule's pool
    # bookkeeping -- the sheltered slice is consumed exactly once.
    cg_offset_remaining = max(0.0, cg_loss_offset)
    # Per-owner MUTABLE running taxable income (issue #363/#618/PR 4). Seeded
    # from each owner's other taxable income (CPP/pension) and grown as that
    # owner's taxable slices are recognized, so successive draws re-bracket at
    # the right rate against that spouse's income. Built fresh each call (pure).
    running_income = {k: spec['other_taxable_income'] for k, spec in owner_specs.items()}
    taxable_by_owner = {k: 0.0 for k in owner_specs}

    for token in drawdown_order:
        if remaining <= 0:
            break
        keys = _DRAWDOWN_SOURCES.get(token)
        if not keys:
            continue
        taxable = token in _TAXABLE_SOURCES or (fhsa_taxable and token == 'fhsa')

        # Issue #618/PR 4: per-owner headroom for a bracket-capped token. The
        # base the headroom fills against is that owner's already-recognized
        # TAXABLE income INCLUDING OAS (`bracket_fill_base`) — OAS is taxable
        # income for bracket purposes, even though it is RECEIVED net of the 15%
        # recovery tax, so the RRSP draw must not "fill" the room OAS already
        # occupies. When no OAS-inclusive base is supplied (None — a caller not
        # opting into #618, e.g. a direct unit test) fall back to that owner's
        # other_taxable_income, preserving the pre-#618 ceiling. Each owner's
        # keys (e.g. the spouse's spousal + own RRSP) share ONE per-owner
        # ceiling; before PR 4 all keys shared the single 'household' ceiling.
        bracket_capped = token in _BRACKET_CAPPED_SOURCES
        token_headroom = {}          # owner -> remaining room (only when capped)
        if bracket_capped:
            for owner_key, spec in owner_specs.items():
                bt = spec['bracket_target']
                if bt is None:
                    continue
                base = (spec['other_taxable_income']
                        if spec['bracket_fill_base'] is None
                        else spec['bracket_fill_base'])
                token_headroom[owner_key] = max(0.0, bt - base)

        # Issue #1002: the 'lif' token's discretionary gross draw is capped at
        # the LIF statutory maximum-withdrawal ceiling for the year. The ceiling
        # is a SINGLE household-level dollar amount (one LIF, attributed to the
        # primary) -- the caller passes the DISCRETIONARY room
        # (``max_withdrawal - forced_minimum_already_taken``) so the forced min
        # (apply_lira_lif) + this discretionary draw never exceed the annual
        # statutory cap. ``None`` (a direct unit-test caller not opting in)
        # disables the cap entirely, preserving the pre-#1002 path (DP#13:
        # None disables, never a hardcoded opinion). A 0.0 ceiling means the LIF
        # has no discretionary room this year (min == max, or no LIF activity) --
        # a hard zero that caps the draw at nothing, NOT a fallback (DP#32).
        lif_capped = token in _LIF_CAPPED_SOURCES and lif_max_withdrawal is not None
        lif_headroom = lif_max_withdrawal if lif_capped else None

        for key in keys:
            if remaining <= 0:
                break
            owner_key = owner_of(key)
            capped = bracket_capped and owner_key in token_headroom
            if capped and token_headroom[owner_key] <= 0:
                continue  # no room left in this owner's target bracket this year
            if lif_capped and lif_headroom <= 0:
                # The LIF's discretionary room is exhausted for the year; stop
                # drawing from it and let the residual shortfall fall through to
                # the NEXT token in drawdown_order (do not silently under-deliver
                # the net target -- the waterfall continues, issue #1002).
                break
            if key == 'non_reg_balance':
                available = non_reg_balance + result.balance_deltas.get(key, 0.0)
            else:
                available = (canada.get(key, 0) or 0) + result.balance_deltas.get(key, 0.0)
            if available <= 0:
                continue
            # Fraction of each gross dollar that is taxable income: fully
            # taxable RRSP/RRIF/LIF/LIRA (and FHSA, if asked), the accrued-gain
            # slice for non-reg, nothing for TFSA.
            if taxable:
                inclusion = 1.0
            elif key == 'non_reg_balance':
                inclusion = gain_frac * cg_inclusion
            else:
                inclusion = 0.0
            max_gross = available
            if capped:
                max_gross = min(max_gross, token_headroom[owner_key])
            if lif_capped:
                max_gross = min(max_gross, lif_headroom)
            # available > 0 and remaining > 0 above, so _price_source_draw
            # always returns a positive gross here (tax-free delivers
            # min(need, available); flat/progressive accumulate a positive
            # first slice) — no zero-take guard is reachable.
            take, net_delivered = _price_source_draw(
                running_income[owner_key], inclusion, remaining, max_gross,
                brackets, flat_rate,
                cg_loss_offset=(cg_offset_remaining
                                if key == 'non_reg_balance' else 0.0))
            result.balance_deltas[key] = result.balance_deltas.get(key, 0.0) - take
            result.total_withdrawn += take
            result.tax_by_balance[key] = (
                result.tax_by_balance.get(key, 0.0) + take - net_delivered)
            taxable_added = take * inclusion
            # Issue #140: the lead tax-free slice _price_source_draw just
            # delivered must NOT be recognized as taxable income (it neither
            # re-brackets nor claws back OAS) -- subtract the sheltered slice
            # here and report it for the pool bookkeeping.
            if key == 'non_reg_balance' and cg_offset_remaining > 0.0:
                sheltered = min(cg_offset_remaining, taxable_added)
                cg_offset_remaining -= sheltered
                result.cg_loss_offset_used += sheltered
                taxable_added -= sheltered
            result.taxable_withdrawn += taxable_added
            # Issue #754: crystallize the realized capital gain on the non-reg
            # slice -- the RAW gain (proceeds x gain_frac), before inclusion. The
            # taxable slice above is cg_inclusion x this; here we surface the
            # 100% figure the AMT base (#710) reads. gain_frac is already floored
            # at 0 by the caller, so a pot at/below ACB contributes nothing.
            if key == 'non_reg_balance':
                result.realized_capital_gain += take * gain_frac
                result.realized_capital_loss += take * loss_frac
            running_income[owner_key] += taxable_added
            taxable_by_owner[owner_key] += taxable_added
            remaining -= net_delivered
            if capped:
                token_headroom[owner_key] -= take
            if lif_capped:
                lif_headroom -= take

    result.net_delivered = net_target - max(0.0, remaining)
    result.taxable_by_owner = taxable_by_owner
    return result


def plan_drawdown_net(net_need: float, drawdown_order: List[str],
                      canada: Dict, non_reg_balance: float,
                      non_reg_acb: float, marginal_rate: float,
                      cg_inclusion: float = 0.5,
                      bracket_target: Optional[float] = None,
                      other_taxable_income: float = 0.0,
                      brackets: Optional[List[Dict]] = None,
                      bracket_fill_base: Optional[float] = None,
                      oas_gross: float = 0.0,
                      oas_clawback_threshold: Optional[float] = None,
                      oas_recovery_rate: float = OAS_RECOVERY_RATE,
                      per_member: Optional[Dict[str, Dict]] = None,
                      lif_max_withdrawal: Optional[float] = None,
                      cg_loss_offset: float = 0.0,
                      oas_taken_back: float = 0.0,
                      fhsa_taxable: bool = False) -> DrawdownResult:
    """Withdraw to hit a NET (after-tax) spending target, per-source tax-aware.

    This is the only drawdown model (#579 — the old blended-rate ``gross``
    path over-drew whenever the lead sources were tax-free and has been
    deleted). It fills the *net* need account by account, grossing up
    **only** the taxable portion of each source:

      - TFSA, and FHSA unless ``fhsa_taxable``: tax-free — $1 withdrawn
        delivers $1 net.
      - Non-registered: only the accrued-gain fraction is taxable (at
        ``cg_inclusion``), so $1 delivers ``1 − gain_frac·incl·rate`` net.
      - RRSP / RRIF / LIF / LIRA: fully taxable — $1 delivers ``1 − rate`` net.

    The extra gross drawn to cover tax leaves the account (it is remitted to
    CRA), sized to the *actual* tax on each source rather than the whole
    need. This removes the systematic over-draw that made early retirement
    (living off tax-free TFSA/non-reg) look far more expensive than it is.

    Issue #363 (progressive re-bracketing, PR 1): when ``brackets`` is supplied
    the taxable portion of each draw is priced at its REAL marginal cost as it
    climbs the table — the incremental tax on a slice is
    ``tax_on_income(before + slice) − tax_on_income(before)``, where ``before``
    is ``other_taxable_income`` plus whatever taxable draw has already been
    recognized this year — instead of one flat rate for the whole draw. The
    scalar ``marginal_rate`` remains a deprecated fallback used only when
    ``brackets`` is absent, so the signature stays additive.

    Issue #363 (OAS clawback, PR 2): when ``oas_gross > 0`` and
    ``oas_clawback_threshold`` is supplied, the 15% OAS recovery tax is folded
    into the draw. Each taxable draw dollar that lifts net income
    (``other_taxable_income + oas_gross + taxable_draw``) above the threshold
    claws back 15 cents of OAS, so in the clawback band the marginal cost of an
    RRSP dollar is its tax rate PLUS 0.15. The draw is grossed up to REPLACE the
    clawed OAS, so the household still nets ``net_need``. This is a genuine
    fixpoint (draw → income → clawback → net the draw must deliver → draw); it is
    resolved by a BOUNDED, DETERMINISTIC iteration of the target
    ``net_need + clawback`` (see ``_MAX_CLAWBACK_ITERS`` for the contraction
    argument). ``DrawdownResult.net_delivered`` is the after-income-tax proceeds
    ``net_need + oas_clawback``; ``oas_clawback`` is the recovery tax the caller
    still has to book as reduced OAS income (single-count — the extra gross
    cancels the OAS
    reduction in the cash-flow identity), and ``net_delivered - oas_clawback`` is
    the true spendable ``net_need``.

    Issue #363 (per-spouse split, PR 4): when ``per_member`` is supplied the
    draw is split across the two spouses' SEPARATE bracket sets (Canada has no
    joint filing). Each taxable balance key is attributed to an owner
    (``_KEY_OWNER``: the primary's own RRSP to the primary; the spousal and the
    spouse's own RRSP to the spouse; the household's single non-reg/LIF/LIRA to
    the primary as representative holder), and its taxable slice re-brackets
    against — and claws back OAS from — THAT spouse's income alone (their own
    ``other_taxable_income``, ``oas_gross``, ``bracket_target`` and
    ``bracket_fill_base``), never the couple's combined stack. The household net
    need stays a SINGLE pooled target the waterfall fills exactly, so money
    conservation is unchanged; only the tax PRICING of each drawn slice is
    per-spouse. Splitting income across two lower bracket sets is weakly
    tax-reducing (each slice sits on a base no higher than the combined one), so
    the split draw is <= the single-schedule draw for the same net. When
    ``per_member`` is None the draw is priced against ONE 'household' schedule
    exactly as before (the pre-PR-4 path, used by direct callers that pass only
    the scalar ``other_taxable_income`` / ``oas_gross`` / ``bracket_*`` args).

    Issue #618 — bracket-filling: when ``drawdown_order`` contains the
    ``'rrsp_bracket_fill'`` token, the combined RRSP/RRIF draw against that
    token is capped at ``max(0, bracket_target - bracket_fill_base)`` — the
    household's remaining room before crossing into the next bracket — rather
    than being drawn without limit. ``bracket_fill_base`` is the household's
    already-recognized TAXABLE income INCLUDING the full OAS: OAS is taxable
    income for bracket purposes even though it is received net of the 15%
    recovery tax, so the draw must not "fill" the room OAS already occupies
    (without this the bracket-fill order over-draws by the OAS slice). When
    ``bracket_fill_base is None`` the base falls back to
    ``other_taxable_income`` (the pre-#618 OAS-excluded ceiling), so callers
    that don't opt in are unaffected. Any of the net need that the cap leaves
    unmet falls through to the next token in ``drawdown_order`` (e.g. TFSA).

    Args:
        net_need: after-tax spending shortfall to cover (>= 0).
        drawdown_order: ordered source tokens.
        canada: jurisdiction_state['canada'] (read-only). It has no
            ``fhsa_spouse_balance``: a caller that sells the second adult's FHSA
            adds that key.
        non_reg_balance: current non-reg balance (top-level).
        non_reg_acb: non-reg adjusted cost base (for the taxable gain fraction).
        marginal_rate: DEPRECATED flat fallback (#579) — the retiree's marginal
            rate on taxable withdrawals (0–<1), used only when ``brackets`` is
            absent. When ``brackets`` is supplied the draw is re-bracketed
            progressively (#363) and this scalar is ignored.
        cg_inclusion: capital-gains inclusion rate (default 0.5).
        bracket_target: income ceiling for the ``'rrsp_bracket_fill'`` token
            (DP#13: ``None`` disables the cap entirely, not a hardcoded
            opinion — the caller supplies a year-versioned bracket boundary).
        other_taxable_income: the household's taxable income already
            recognized this year from other sources (CPP/pension), used to size
            the ``rrsp_bracket_fill`` headroom, as the running base the
            progressive draw stacks on (#363), AND as the non-OAS part of the
            clawback base (PR 2).
        brackets: combined year-versioned tax brackets (DP#20). When supplied,
            the taxable draw is re-bracketed progressively (#363); when ``None``
            the deprecated flat ``marginal_rate`` prices the whole draw (#579).
        bracket_fill_base: the OAS-INCLUSIVE taxable base the
            ``'rrsp_bracket_fill'`` headroom fills against (#618): CPP +
            pension + full OAS. ``None`` (the default) falls back to
            ``other_taxable_income`` — the pre-#618 OAS-excluded ceiling — so
            it only affects the headroom cap, never the progressive tax base
            or the clawback base (both of which keep OAS out of
            ``other_taxable_income`` and add ``oas_gross`` separately, so
            threading OAS here does not double-count it).
        oas_gross: gross annual OAS subject to the recovery tax (0.0 disables
            the clawback fold — DP#32: a genuine zero-OAS household, not a
            fallback). In the single-schedule mode this is combined across
            members; in the ``per_member`` split (PR 4) each spouse's own gross
            OAS drives that spouse's own clawback.
        oas_clawback_threshold: OAS recovery-tax threshold for the year
            (``None`` disables the clawback fold — the caller supplies a
            year-versioned value, DP#20). Shared across spouses (the statutory
            threshold is per-person but identical each year).
        oas_recovery_rate: OAS recovery-tax rate (statutory 15%).
        oas_taken_back: issue #691. The OAS recovery tax the caller has already
            booked this year, for a second draw in the same year. Only the rest
            is replaced and returned as ``oas_clawback``. 0.0 for the first draw.
            ``oas_gross`` stays the full OAS, not reduced by this amount. A
            second draw must also add the first one's ``taxable_by_owner`` to
            ``other_taxable_income`` (and to ``bracket_fill_base``, if used).
            Ignored when ``per_member`` is given: each spouse's dict has its own.
        per_member: issue #363 PR 4. ``None`` (default) prices the whole draw
            against ONE 'household' schedule (the pre-PR-4 behaviour, driven by
            the scalar ``other_taxable_income`` / ``oas_gross`` / ``bracket_*``
            args above). When supplied it is ``{'primary': {...}, 'spouse':
            {...}}`` where each spouse's dict carries its OWN
            ``other_taxable_income``, ``oas_gross``, ``bracket_target``,
            ``bracket_fill_base`` and ``oas_taken_back``; the draw is then split
            across the two
            spouses' separate bracket sets (see ``_KEY_OWNER``). The scalar args
            are ignored for the split's tax base when ``per_member`` is present.
        lif_max_withdrawal: issue #1002. The LIF statutory
            maximum-withdrawal ceiling for the year -- the DISCRETIONARY room
            left after the forced minimum (apply_lira_lif) already took its
            statutory slice, i.e. ``fund.maximum_withdrawal(year) -
            lif_withdrawal_already_taken``. The ``'lif'`` token's gross draw is
            capped at this amount so the forced minimum + discretionary draw
            never exceed the annual statutory cap (the forced path already
            enforces the cap on its own slice; this caps the remainder). ``None``
            (default -- a direct unit-test caller not opting in) disables the
            cap entirely, preserving the pre-#1002 path (DP#13: None disables,
            never a hardcoded opinion). A ``0.0`` ceiling is a HARD zero (the
            LIF has no discretionary room this year -- min == max, or no LIF
            activity): the ``'lif'`` draw is capped at nothing and the residual
            shortfall falls through to the next token in ``drawdown_order``
            (DP#32: zero is a value, not a fallback). Reuses the same
            ``fund.maximum_withdrawal`` primitive the forced path uses (DP#10:
            locked_in_account.py owns LIF rules).
        cg_loss_offset: issue #140. The includable dollars of the NON-REG
            source's taxable slice the capital-loss carry-forward pool can
            shelter this year (the pool carried in, minus whatever pricing
            already consumed earlier in the year). The first ``cg_loss_offset``
            includable dollars of the non-reg draw are delivered tax-free as a
            lead slice (see ``_price_source_draw``); the sheltered slice is
            excluded from ``taxable_withdrawn`` and reported on
            ``DrawdownResult.cg_loss_offset_used`` for the ``capital_loss``
            rule's pool bookkeeping. 0.0 (the default -- no pool, or a caller
            not opting in) preserves the pre-#140 pricing byte-for-byte. Only
            the non-reg source is ever sheltered: a capital loss shelters
            capital gains, never ordinary RRSP/RRIF income.
        fhsa_taxable: issue #691. True prices FHSA money as ordinary income of
            its owner, as the law does when it doesn't buy a first home. False
            keeps it tax-free, which the planned withdrawal still does (#598).

    Returns:
        DrawdownResult with gross/taxable withdrawn, per-key balance deltas, and
        (PR 2) the ``oas_clawback`` the draw triggered.
    """
    if net_need <= 0:
        return DrawdownResult()
    flat_rate = max(0.0, min(0.95, marginal_rate))
    gain_frac = ((non_reg_balance - non_reg_acb) / non_reg_balance
                 if non_reg_balance > 0 else 0.0)
    loss_frac = min(0.0, gain_frac)
    gain_frac = max(0.0, min(1.0, gain_frac))

    # Issue #363 PR 4: resolve the owner schedule(s) the taxable draw prices
    # against. Single-schedule (per_member is None) routes every key to one
    # 'household' owner carrying the scalar args — byte-identical to the pre-PR-4
    # behaviour. The per-member split gives each spouse its own bracket stack,
    # OAS and headroom; the household net need stays a single pooled target.
    if per_member is None:
        owner_specs = {'household': {
            'other_taxable_income': other_taxable_income,
            'oas_gross': oas_gross,
            'bracket_target': bracket_target,
            'bracket_fill_base': bracket_fill_base,
            'oas_taken_back': oas_taken_back,
        }}
        def owner_of(key):
            return 'household'
    else:
        owner_specs = {
            owner: {
                'other_taxable_income': spec.get('other_taxable_income', 0.0),
                'oas_gross': spec.get('oas_gross', 0.0),
                'bracket_target': spec.get('bracket_target'),
                'bracket_fill_base': spec.get('bracket_fill_base'),
                'oas_taken_back': spec.get('oas_taken_back', 0.0),
            }
            for owner, spec in per_member.items()
        }
        # A key with no explicit owner (a tax-free TFSA) is immaterial to
        # tax; attribute it to any existing owner so its (zero-taxable) slice
        # has a stack to sit on. The primary always exists in the split.
        _default_owner = 'primary' if 'primary' in owner_specs else next(iter(owner_specs))
        def owner_of(key):
            return _KEY_OWNER.get(key, _default_owner)

    def _fill(net_target: float) -> DrawdownResult:
        return _draw_sources_to_net(
            net_target, drawdown_order, canada, non_reg_balance,
            flat_rate, gain_frac, cg_inclusion, brackets,
            owner_specs, owner_of, lif_max_withdrawal, cg_loss_offset, loss_frac,
            fhsa_taxable)

    # No OAS to claw back (no owner has OAS, or the caller did not supply a
    # threshold): the draw is exactly the PR-1 progressive fill of net_need.
    any_oas = any(spec['oas_gross'] > 0.0 for spec in owner_specs.values())
    if not (any_oas and oas_clawback_threshold is not None):
        return _fill(net_need)

    # OAS-clawback fixpoint (issue #363 PR 2, per-spouse in PR 4). ``clawback``
    # is the TOTAL recovery tax the draw must additionally replace — the sum of
    # each owner's own clawback, computed on THAT owner's own income (its other
    # taxable income + its gross OAS + its own recognized taxable draw). Each
    # pass re-drives the pooled draw to ``net_need + clawback`` and recomputes.
    # Bounded + deterministic: each owner's map is a contraction (see
    # _MAX_CLAWBACK_ITERS), so their sum is too.
    clawback = 0.0
    converged = False
    for _ in range(_MAX_CLAWBACK_ITERS):
        probe = _fill(net_need + clawback)
        by_owner = {}
        for owner, spec in owner_specs.items():
            og = spec['oas_gross']
            if og <= 0.0:
                continue
            income = (spec['other_taxable_income'] + og
                      + probe.taxable_by_owner.get(owner, 0.0))
            owed = min(
                og,
                max(0.0, income - oas_clawback_threshold) * oas_recovery_rate)
            by_owner[owner] = max(0.0, owed - spec['oas_taken_back'])
        new_clawback = sum(by_owner.values())
        converged = abs(new_clawback - clawback) <= _CLAWBACK_TOL
        clawback = new_clawback
        if converged:
            break
    if not converged:
        raise RuntimeError(
            f"OAS clawback fixpoint did not converge in {_MAX_CLAWBACK_ITERS} "
            f"iterations (last clawback {clawback:.6f}); refusing to return an "
            f"under-resolved draw (AGENTS.md: prefer the loud failure)")

    result = _fill(net_need + clawback)
    result.oas_clawback = clawback
    result.oas_clawback_by_owner = by_owner
    return result


def price_forced_rrif_tax(other_taxable_income: float, oas_gross: float,
                          prior_taxable_draw: float, forced_taxable: float,
                          brackets: Optional[List[Dict]],
                          oas_clawback_threshold: Optional[float],
                          oas_recovery_rate: float = OAS_RECOVERY_RATE,
                          flat_rate: float = 0.0):
    """Income tax + incremental OAS recovery tax on a FORCED, fixed taxable
    RRIF-minimum withdrawal (issue #825).

    The mandatory RRIF minimum (``apply_rrif_minimum``) forces out a FIXED
    taxable amount whose after-income-tax proceeds are reinvested in non-reg.
    Its tax used to be a flat placeholder marginal rate evaluated at a nominal
    ``$40,000`` slice, with the OAS clawback the minimum triggers omitted
    entirely. This prices it with the SAME machinery the discretionary drawdown
    uses (``plan_drawdown_net``) — no parallel model:

      - Progressive re-bracketing (#363 PR 1): the forced slice is priced as
        ``tax_on_income(base + forced) − tax_on_income(base)``, where ``base`` is
        this spouse's other taxable income (CPP/pension) plus the discretionary
        taxable draw ALREADY recognized this year — OAS kept out of the
        income-tax base exactly as ``plan_drawdown_net`` does (OAS is handled via
        the clawback below, not re-bracketed here).
      - OAS clawback (#363 PR 2): the INCREMENTAL 15% recovery tax the forced
        slice triggers, ``clawback(claw_base + forced) − clawback(claw_base)``,
        where the clawback base adds gross OAS (the PR-2 convention). Only the
        increment is returned — the discretionary draw already booked the
        clawback its own taxable draw caused (``apply_retirement_drawdown``).

    Unlike ``plan_drawdown_net`` this needs no clawback fixpoint: the forced
    amount is FIXED (not grossed up to hit a net target), so both terms are
    closed-form. Per-spouse pricing (#363 PR 4) is the caller's job — it invokes
    this once per spouse with that spouse's own bases.

    ``brackets`` absent falls back to the deprecated flat ``flat_rate`` (the
    retiree marginal rate), matching ``_price_source_draw``'s #579 residual;
    the live fold always supplies year-versioned brackets.

    Returns ``(income_tax, oas_clawback_increment)``, both ``>= 0``.
    """
    if forced_taxable <= 0:
        return 0.0, 0.0
    base = other_taxable_income + prior_taxable_draw
    if brackets:
        from tax_calculator import tax_on_income
        income_tax = (tax_on_income(base + forced_taxable, brackets)
                      - tax_on_income(base, brackets))
    else:
        income_tax = forced_taxable * max(0.0, min(0.95, flat_rate))
    oas_clawback = 0.0
    if oas_gross > 0.0 and oas_clawback_threshold is not None:
        claw_base = other_taxable_income + oas_gross + prior_taxable_draw
        before = min(oas_gross,
                     max(0.0, claw_base - oas_clawback_threshold) * oas_recovery_rate)
        after = min(oas_gross,
                    max(0.0, claw_base + forced_taxable - oas_clawback_threshold)
                    * oas_recovery_rate)
        oas_clawback = max(0.0, after - before)
    return max(0.0, income_tax), oas_clawback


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
        flat_rate: deprecated flat fallback when no brackets (matches
            ``_price_source_draw``'s contract).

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
