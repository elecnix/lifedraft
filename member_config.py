#!/usr/bin/env python3
"""Pure config-reading member helpers (DP#25 data layer).

These helpers read the raw config dict's ``family.members`` list and
derive structural facts (which member is the primary/spouse, how many adults
accumulate, how many years the horizon spans) WITHOUT touching any simulation
machinery -- no tax brackets, no return models, no strategy engine. They are
therefore data-layer utilities (DP#25 layer 1) that the scenario, simulation,
and reporting layers may all depend on inward.

They previously lived in ``simulation_config.py`` (simulation layer), which
forced the scenario layer (``scenario_discovery.py``) to import from the
simulation layer to reach them -- a DP#25 outward dependency (issue #998).
Relocating them here inverts that: ``simulation_config`` now imports them from
this lower layer (simulation -> data, inward), and ``scenario_discovery``
imports them from here directly (scenario -> data, inward).

Behaviour is byte-identical: the function bodies are moved verbatim, and every
existing call site is updated to the new single spelling (DP#9 -- no shim, no
re-export from ``simulation_config``).
"""

from typing import Dict, List, Optional


def find_member_by_role(members: List[Dict], role: str, default=None):
    """The single seam (#699) resolving a role label to its member dict.

    Every "which dict is the primary/spouse" lookup in the engine, optimizer,
    scenario and reporting layers goes through here (directly, or via the
    :meth:`SimulationConfig.member_by_role` method that delegates to it) instead
    of an inline ``next(m for m in members if m.get('role') == ...)``. That
    gives the multi-generation rewrite (#643) exactly one place to change when
    identity stops being a role string and becomes a relationship-graph
    traversal -- today it resolves by role and returns the very same object the
    inline idiom did (a representation change, not a behaviour change).

    ``default`` is returned when no member has that role. It is an explicit
    argument (not ``x or DEFAULT``, DP#32) so a caller that needs the historical
    ``{}`` sentinel passes its own fresh ``{}`` at the call site.
    """
    return next((m for m in members if m.get('role') == role), default)


def adult_members(members: List[Dict]) -> List[Dict]:
    """The adult members in canonical order: primary first, then spouse, then
    any additional accumulating adults in declared order (#699/#899).

    Excludes children (``role == 'child'``). Absent primary/spouse roles are
    simply omitted, so a lone primary yields ``[primary]``.

    Issue #899 (part a): the two-slot compute is uncapped to N ACCUMULATING
    adults, so this seam no longer caps at the primary couple -- an extra adult
    (any non-child member beyond primary/spouse, admitted by
    ``input_contract`` only when it is a pure accumulator across the horizon)
    follows the couple, preserving primary-then-spouse iteration order. For a
    two-adult household there are no such extras, so this returns exactly
    ``[primary, spouse]`` -- byte-identical to the pre-#899 seam.
    """
    primary = find_member_by_role(members, 'primary')
    spouse = find_member_by_role(members, 'spouse')
    couple = [m for m in (primary, spouse) if m is not None]
    couple_ids = {id(m) for m in couple}
    extras = [m for m in members
              if m.get('role') != 'child' and id(m) not in couple_ids]
    return couple + extras


def projection_span(*, horizon_age: Optional[int], start_year: int,
                    members: List[Dict], projection_years: int) -> int:
    """Years to simulate, derived from the horizon (DP#1, DP#3).

    ``assumptions.horizon_age`` is the source of truth for "plan until the
    primary turns N" — a *rule*, not a count. The span is computed against the
    primary's ``birth_year`` and ``start_year`` so it stays correct when either
    moves; a hand-counted ``projection_years`` would go stale (DP#1).

    The last simulated year is the one in which the primary reaches
    ``horizon_age``, so the span is inclusive of both endpoints::

        span = horizon_age - (start_year - birth_year) + 1

    Falls back to the explicit ``projection_years`` when no ``horizon_age`` is
    given, or when the primary has no ``birth_year`` and the horizon therefore
    cannot be dated (DP#13: defaults are fallbacks, not opinions).

    Args:
        horizon_age: age the primary reaches in the final simulated year.
        start_year: first simulated calendar year.
        members: family members (the one with role 'primary' dates the horizon).
        projection_years: explicit span, used as the fallback.

    Returns:
        Number of years to simulate (always >= 1).
    """
    if not horizon_age:
        return projection_years
    primary = find_member_by_role(members, 'primary')
    birth_year = (primary or {}).get('birth_year')
    if not birth_year:
        return projection_years
    age_at_start = start_year - birth_year
    return max(1, horizon_age - age_at_start + 1)


def self_employment_net_amount(seg: Dict) -> float:
    """Issue #980 (T2125): the NET business income of ONE self_employment
    income segment = gross fees less deductible professional expenses.

    A self-employed professional's tax base is NET business income, not gross
    fees: gross minus the T2125 expenses (home-office business-use-%,
    professional dues + mandatory liability insurance, professional
    development, meals/entertainment at 50% inclusion). That net -- NOT the
    gross -- feeds tax, the self-employed contribution stack (#978 QPP both
    halves + QPIP + individual HSF), and RRSP-room accrual (ITA s.146(1)
    "earned income" is net self-employment income, not gross).

    ``expenses_annual`` is the single-scalar T2125 total the schema declares
    on a self_employment income segment ($defs/income.expenses_annual /
    $defs/income_override.expenses_annual) -- one spelling of the 'net =
    gross - expenses' fact, the SAME shape the structurally identical rental
    case uses (``property[kind=rental].expenses_annual``, CRA T776), not a
    per-category block the engine merely sums (DP#2: the per-category
    breakdown is the user's record-keeping, not engine logic; DP#7: model
    the net-income mechanism, not the branded T2125 form's line items; DP#9:
    one spelling of the same fact, not two). The user enters meals already at
    the 50% inclusion the CRA admits, since the engine models the net total,
    not per-category inclusion.

    DP#32 absence-safe: a segment with NO ``expenses_annual`` key (or null)
    has zero expenses, so net == gross -- byte-identical to pre-#980. The
    explicit ``is None`` test (not ``or 0.0``) keeps a legitimately-declared
    ``0`` expenses value honest (DP#32: zero is a value, not a fallback;
    ``or`` would be mechanically flagged by the architecture guard and would
    conflate 'absent' with 'present and zero' -- though both yield 0 here, the
    guard cannot know that, and the explicit form documents the intent).
    A negative net is left AS-IS: a deductible loss carried against other
    income is the user's T2125 reality, not an engine opinion (a self-
    employment loss IS deductible; flooring it at zero would silently drop a
    real deduction -- the 'returning 0 on <= 0' trap the codebase has fallen
    into before).

    Pure function (DP#3): same inputs → same output. ``member_income`` reads
    it once for the tax base, the RRSP room and the contribution stack (DP#9).
    """
    amount = seg["amount"]
    expenses = seg.get("expenses_annual")
    if expenses is None:
        return amount
    return amount - expenses


def snapshot_pay(incomes: List[Dict]) -> float:
    """The yearly pay on the snapshot date: every job, and every business net of expenses."""
    return sum((self_employment_net_amount(i) if i['kind'] == 'self_employment'
                else i['amount'] for i in incomes if i['at_snapshot'] == 'held'), 0.0)


def pay_growth(kind: str, start: str, salary_growth: float, year: int,
               snapshot_year: int) -> float:
    """What a declared yearly amount is multiplied by in calendar ``year`` (#619).

    The amount is the pay when it starts, or at the snapshot if it has started by then. Pay
    from work grows on each January 1 after that. Employment insurance and insurance
    benefits don't grow.
    """
    if kind not in ('employment', 'self_employment'):
        return 1.0
    return (1 + salary_growth) ** max(0, year - max(snapshot_year, int(start[:4])))
