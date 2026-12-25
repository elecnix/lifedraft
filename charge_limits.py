#!/usr/bin/env python3
"""OSFI B-20 charge geometry, and the typed refusals it protects.

Split out of ``simulation_config.py`` (which had grown to 3,353 lines / 184 KB
and was unreviewable in one piece). This module holds ONE concept: a registered
charge against a property is a single, bounded facility -- the amortizing
mortgage and the revolving HELOC are carved out of it, not independent
borrowing sources -- plus the three ``ValueError`` subclasses raised when a
config would breach that geometry rather than being silently simulated.

Pure arithmetic and exception types: no imports, no config-shape knowledge.
"""

# ── Issue #664: the charge as a first-class concept ─────────────────────────
#
# On a readvanceable/all-in-one mortgage (Manulife One, Scotia STEP, BNC
# All-in-One), the amortizing mortgage and the revolving HELOC are carved out
# of ONE registered charge against the property with ONE combined limit. They
# are not independent borrowing sources -- paying the mortgage down is what
# *creates* HELOC room; drawing the HELOC is what *consumes* it.
#
# OSFI's "Clarification on the Treatment of Innovative Real Estate Secured
# Lending Products under Guideline B-20" (Combined Loan Plan guidance,
# osfi-bsif.gc.ca) states: the overall CLP limit (amortizing + revolving)
# cannot exceed 80% LTV -- the legal maximum for an uninsured mortgage. Any
# lending above 65% LTV must be amortizing and non-readvanceable; principal
# payments applied to the segment above 65% must be matched by a reduction in
# the overall authorized limit, until the CLP's combined limit is back down to
# 65% LTV. In other words: the REVOLVING/readvanceable segment on its own is
# capped at 65% LTV, independent of the 80% combined cap.
OSFI_B20_CHARGE_LTV_MAX = 0.80
OSFI_B20_REVOLVING_LTV_MAX = 0.65

# Dollar tolerance for charge-limit comparisons (floating-point rounding, not
# a policy margin).
_CHARGE_TOLERANCE = 0.01


def charge_limit(house_value: float, charge_ltv_limit: float = OSFI_B20_CHARGE_LTV_MAX) -> float:
    """The combined-facility ceiling of ONE registered charge against a
    property (issue #664): mortgage balance + drawn/limit revolving HELOC
    must fit inside this. ``charge_ltv_limit`` is a fallback (DP#13), not an
    opinion -- pass a config's own declared ``charge_ltv_limit`` when one is
    known (e.g. ``charge_limit(config.house_value, config.charge_ltv_limit)``).
    """
    return house_value * charge_ltv_limit


def heloc_revolving_limit(house_value: float, heloc_ltv_limit: float = OSFI_B20_REVOLVING_LTV_MAX) -> float:
    """The revolving-only ceiling (OSFI B-20): independent of the 80%
    combined cap, the readvanceable/revolving segment alone may not exceed
    65% LTV -- lending between 65% and 80% must be amortizing and
    non-readvanceable.
    """
    return house_value * heloc_ltv_limit


def charge_room_for_readvance(house_value: float,
                               mortgage_balance: float,
                               drawn_revolving: float,
                               charge_ltv_limit: float = OSFI_B20_CHARGE_LTV_MAX,
                               heloc_ltv_limit: float = OSFI_B20_REVOLVING_LTV_MAX) -> float:
    """How much a readvanceable line may advance right now, given the
    charge it shares with the mortgage (issue #681).

    This is THE readvanceable-mortgage mechanism, stated once (DP#7: the
    mechanism, not the branded product; DP#9: once, not per caller). The
    charge registered against the property is FIXED, so paying mortgage
    principal down is what CREATES line room, and drawing the line is what
    CONSUMES it. The line cannot advance past the charge -- when the charge
    is full, the readvance stops (returns 0.0, never negative).

    Two ceilings bind, whichever is lower (OSFI B-20, see the module
    constants):

      - the COMBINED charge (80% LTV): the amortizing mortgage plus the
        drawn revolving balance must fit inside ``charge_limit``;
      - the REVOLVING-only ceiling (65% LTV): the drawn revolving balance
        alone must fit inside ``heloc_revolving_limit``, independent of how
        much combined room the 80% cap leaves -- lending between 65% and 80%
        must be amortizing and non-readvanceable, i.e. it cannot be
        readvanced into the line at all.

    Pure function (DP#3): same inputs, same output; no state, no clamping of
    its own inputs.

    Args:
        house_value: the appraised value the charge is registered against.
        mortgage_balance: the amortizing segment's balance right now.
        drawn_revolving: the revolving segment's DRAWN balance right now
            (SM-readvanced + any personal-draw margin) -- not its limit.
        charge_ltv_limit: combined ceiling as a fraction of house_value.
        heloc_ltv_limit: revolving-only ceiling as a fraction of house_value.

    Returns:
        The advanceable room, in [0, inf).
    """
    combined_room = charge_limit(house_value, charge_ltv_limit) - (mortgage_balance + drawn_revolving)
    revolving_room = heloc_revolving_limit(house_value, heloc_ltv_limit) - drawn_revolving
    return max(0.0, min(combined_room, revolving_room))


class ChargeLimitExceededError(ValueError):
    """DP#32 (issue #664): total secured debt against a property's single
    registered charge exceeds the charge's LTV ceiling. On a readvanceable/
    all-in-one mortgage the mortgage and the HELOC share ONE charge and are
    NOT independent borrowing sources -- refused loudly rather than silently
    modeled as a >100% LTV facility.
    """


class MissingRefinanceAmortizationError(ValueError):
    """DP#32 (issue #655): a cash-out refinance is a NEW LOAN with its own
    amortization. The overlay refuses to silently inherit the incumbent
    mortgage's remaining amortization when no refinance amortization is
    declared or supplied -- doing so overstates the required payment by
    roughly 2x on a near-payoff mortgage.
    """


class ReadvanceableWithoutPropertyError(ValueError):
    """DP#32 (issue #681/#657): the readvanceable-mortgage strategy is a claim
    on a charge registered against a PROPERTY, but no property value was
    declared, so the line's advanceable room is unknowable -- refused loudly.

    This is a TYPED infeasibility, not a bug: when the optimizer's grid sweeps
    ``use_readvanceable=[True, False]`` over a household with no property, the
    ``True`` branch is a legitimately-infeasible sweep point (like an LTV the
    property cannot support). Issue #657: the optimizer catches THIS narrowly
    and reports it as ``is_infeasible`` with a reason, rather than crashing the
    whole run OR swallowing it into a silent ``-inf`` row. A subclass of
    ValueError so the direct FamilySimulation path still fails loud for callers
    that hand-build an impossible config.
    """


def refuse_refinance_over_charge(*, cash_out: float, house_value: float,
                                 mortgage: float, drawn: float, room: float,
                                 secured_credit_limit: float,
                                 charge_ltv_limit: float,
                                 owed_by_others: float,
                                 home_share: float) -> None:
    """Refuse a refinance when the charge can't secure everything the household
    could then owe against its home (#657).

    Args:
        cash_out: what the refinance borrows on top of the mortgage.
        house_value: 0 means there is no home, so nothing can be secured.
        mortgage: the balance after the refinance.
        drawn: what is already owed on the home-equity line. A refinance does
            not repay it.
        room: what the line can still advance after the refinance used its share.
        secured_credit_limit: the whole limit of a line of credit the home also
            secures, as when the document is loaded; 0 without one.
        charge_ltv_limit: the charge, as a fraction of ``house_value``.
        owed_by_others: what people outside the couple owe on the home (#696).
        home_share: the couple's share of the home (#768).

    Raises:
        ChargeLimitExceededError: they add up to more than the charge, or the
            couple's own part to more than its share of the home allows.
    """
    own_limit = charge_limit(house_value * home_share, charge_ltv_limit)
    own_debt = mortgage + drawn + room + secured_credit_limit
    if home_share < 1 and own_debt > own_limit + _CHARGE_TOLERANCE:
        raise ChargeLimitExceededError(
            f"A ${cash_out:,.0f} cash-out brings what the couple could owe on the home to "
            f"${own_debt:,.0f}. That is more than ${own_limit:,.0f}, {charge_ltv_limit:.0%} "
            f"of the couple's own share of the home. This limit is our assumption, not a "
            f"legal rule.")
    limit = charge_limit(house_value, charge_ltv_limit)
    secured = mortgage + drawn + room + secured_credit_limit + owed_by_others
    if secured <= limit + _CHARGE_TOLERANCE:
        return
    against = (f"the ${limit:,.0f} charge limit ({charge_ltv_limit:.0%} of the "
               f"${house_value:,.0f} house value)" if house_value > 0
               else "nothing: there is no home to secure it")
    raise ChargeLimitExceededError(
        f"A ${cash_out:,.0f} cash-out brings the mortgage to ${mortgage:,.0f}. With "
        f"${drawn:,.0f} drawn on the home-equity line, ${room:,.0f} it can still "
        f"advance and a ${secured_credit_limit:,.0f} secured line of credit, "
        + (f"plus ${owed_by_others:,.0f} that others owe on the home, "
           if owed_by_others else "") + "that "
        f"is ${secured:,.0f} of secured debt against {against}.")


def highest_refinance_ltv(*, ltv_max: float, house_value: float, drawn: float,
                          secured_credit_limit: float, charge_ltv_limit: float,
                          owed_by_others: float, home_share: float) -> float:
    """The largest loan-to-value a refinance can reach without breaking
    ``refuse_refinance_over_charge`` (#657): ``ltv_max``, or what the charge has
    left once the other debts have their share of it, when that is less.

    The line's room has no part in it, because a refinance uses that room first.
    Without a home there is nothing to borrow against: 0.
    """
    if house_value <= 0:
        return 0.0
    limit = charge_limit(house_value, charge_ltv_limit)
    if home_share < 1:
        # The loan-to-value counts what others owe, but this limit doesn't (#768).
        limit = min(limit, limit * home_share + owed_by_others)
    left = limit - drawn - secured_credit_limit
    if left >= house_value * ltv_max - _CHARGE_TOLERANCE:
        # Compared in dollars: dividing back can land just under ``ltv_max``.
        return ltv_max
    return max(0.0, left / house_value)


def cash_out_to_reach(ltv: float, *, house_value: float, mortgage: float) -> float:
    """What a refinance to ``ltv`` borrows on top of ``mortgage``, never
    negative. Less than a cent is rounding, not a loan: a ratio multiplied back
    into dollars rarely gives the mortgage exactly."""
    cash_out = house_value * ltv - mortgage
    return cash_out if cash_out > _CHARGE_TOLERANCE else 0.0


def format_ltv(ltv: float) -> str:
    """80% or 79.2%: a decimal only when there is one to show."""
    return f"{ltv:.0%}" if abs(ltv - round(ltv, 2)) < 0.0005 else f"{ltv:.1%}"
