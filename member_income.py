"""What one adult is paid in one calendar year, from their dated incomes.

Below the simulation layer (DP#25): the yearly and monthly folds read a person's pay here,
and so does the pension estimate of each plan. Pure functions (DP#3).
"""

from dataclasses import replace
from typing import Dict, List, NamedTuple, Optional, Tuple

from member_config import self_employment_net_amount
from simulation_config import SimulationConfig


# ── Issue #674: dated income segments + earned-income-vs-taxable-income ────
#
# The dated income-segment blending below is GENERIC income arithmetic (epic
# #795 bite 3): it derives a year's income from stored ``[from, to)`` windows by
# day count, the way ``age_in(year)`` derives age from a birth date (DP#1), so
# it is core arithmetic. The ONE program-shaped
# fragment -- the ITA s.146(1) earned-income classification that decides which
# ``kind`` accrues RRSP room -- is Canadian tax law and now lives in the Canada
# jurisdiction module (DP#10/DP#25). ``_income_components_for_year`` LAZY-imports
# ``is_earned_income`` from there (DP#25: no jurisdiction import at module
# scope) and routes each segment's ``kind`` through it. See
# countries/canada/earned_income.py.


def _income_components_for_year(base_amount: float, segments: Optional[List[Dict]],
                                 calendar_year: int, salary_growth: float,
                                 year_index: int,
                                 base_starts: Optional[List[Dict]] = None,
                                 base_stops: Optional[List[Dict]] = None,
                                 ) -> Tuple[float, float]:
    """Issue #674 (Gap 1 + Gap 2): ``(total_income, earned_income)`` for ONE
    family member for ONE calendar year.

    ``segments`` is ``PayByState.replacing`` -- a list of dated
    overrides (``{'kind', 'amount', 'from', 'to'}``, ``to=None`` meaning
    open-ended) attached by ``optimize.py``'s ``_apply_income_scenario``.
    DP#1: the source of truth is the stored ``[from, to)`` window, never a
    flat whole-horizon number -- this function derives the year's income
    from those dates every time it's called, the same way ``age_in(year)``
    is derived from a birth date.

    For whatever part of the calendar year no segment covers, the base
    salary-grown employment income applies (``base_amount * (1 +
    salary_growth) ** year_index`` -- the engine's pre-#674 behaviour,
    unchanged when no segments are declared at all). The two are blended by
    DAY COUNT, so a mid-year shock (job loss March 1, back to work November
    1) is not rounded up to a full year of EI, nor a full year of lost room
    -- exactly the coarsening DP#1 warns against.

    ``total_income`` is what tax/cash-flow reads (EI IS taxable income).
    ``earned_income`` is what RRSP-room accrual reads -- only the fraction
    of the year covered by an ``EARNED_INCOME_KINDS`` segment, or by the
    base income (always employment), counts.

    Issue #980 (T2125): a ``self_employment`` segment contributes its NET
    business income (gross fees - ``expenses_annual``) to BOTH
    ``total_income`` and ``earned_income``, via
    :func:`self_employment_net_amount` -- the same net the #978
    contribution-stack base reads -- so tax, RRSP room, and the QC stack
    all see the net, not the gross (one spelling, DP#9). A segment with no
    ``expenses_annual`` contributes its gross amount unchanged
    (byte-identical to pre-#980, DP#32 absence-safe).

    Declared segments must not overlap -- silently using one and dropping
    the other is exactly the "returning the first match" trap this codebase
    has fallen into before (AGENTS.md); it raises ``ValueError`` instead.

    Issue #492: ``base_starts`` is ``PayByState.starts`` -- the parts
    of ``base_amount`` (``{'amount', 'from'}``, annual rates) that began on
    ``from``. Each part is paid only on the uncovered days on and after its
    ``from``, so an income that started in March is not paid from January 1
    in its first year. A start in an earlier year has no effect. The parts
    are slices of the base, so together they may not exceed it; a larger sum
    would pay a negative salary and raises ``ValueError`` instead.

    Issue #517: ``base_stops`` is ``PayByState.stops`` -- the parts of
    ``base_amount`` (``{'amount', 'to'}``) that end on ``to``. Each part is not
    paid on the uncovered days on and after its ``to``, in any year, so a
    declared end of employment stops the salary instead of being ignored after
    the ``as_of`` year. The same ``ValueError`` guards their sum.
    """
    from datetime import date
    # DP#25: the ITA s.146(1) earned-income classification is Canadian tax law;
    # lazy-import it (no jurisdiction import at module scope).
    from countries.canada.earned_income import is_earned_income

    year_start = date(calendar_year, 1, 1)
    year_end = date(calendar_year + 1, 1, 1)
    days_in_year = (year_end - year_start).days

    parsed = []
    for seg in (segments or []):
        seg_from = date.fromisoformat(seg["from"])
        seg_to = date.fromisoformat(seg["to"]) if seg.get("to") else None
        # Issue #980 (T2125): a self_employment segment's tax base and RRSP-
        # room base are its NET business income (gross - expenses_annual),
        # not its gross fees. Thread the segment through the net helper so
        # both total_income (tax) and earned_income (RRSP room) read the net.
        # Other kinds have no expenses_annual (the schema only declares it on
        # self_employment), so the helper returns their gross amount unchanged.
        net_amount = (self_employment_net_amount(seg)
                      if seg.get("kind") == "self_employment" else seg["amount"])
        # Issue #516: a tax-free disability benefit covers its days (the base
        # salary is not paid on them) but is not taxable income; it is paid
        # through _tax_free_income_for_year instead.
        if seg.get("taxable") is False:
            net_amount = 0.0
        parsed.append((seg_from, seg_to, seg["kind"], net_amount))
    parsed.sort(key=lambda s: s[0])

    for i in range(1, len(parsed)):
        prev_from, prev_to, _, _ = parsed[i - 1]
        cur_from, _, _, _ = parsed[i]
        if prev_to is None or prev_to > cur_from:
            raise ValueError(
                f"Two incomes would replace the same salary at the same time: one from "
                f"{prev_from} {'with no end' if prev_to is None else f'to {prev_to}'}, and one "
                f"from {cur_from}. They are a job in people[].incomes[] that starts after "
                f"as_of, or an override in decisions.income[]. Change their from and to dates "
                f"so that they don't overlap (issue #674)."
            )

    total_income = 0.0
    earned_income = 0.0
    covered_days = 0
    covered = []
    for seg_from, seg_to, kind, amount in parsed:
        overlap_start = max(seg_from, year_start)
        overlap_end = min(seg_to, year_end) if seg_to is not None else year_end
        if overlap_end <= overlap_start:
            continue
        covered.append((overlap_start, overlap_end))
        days = (overlap_end - overlap_start).days
        covered_days += days
        fraction = days / days_in_year
        total_income += amount * fraction
        if is_earned_income(kind):
            earned_income += amount * fraction

    starts = []
    for start in (base_starts or []):
        starts.append((date.fromisoformat(start["from"]), start["amount"]))
    if sum(amount for _, amount in starts) > base_amount:
        raise ValueError(
            f"The jobs in people[].incomes[] that start this year pay "
            f"{sum(a for _, a in starts)} a year, more than the {base_amount} a year this "
            f"projection pays for all the jobs. An income scenario in decisions.income[] "
            f"may state a lower amount for the same person (issue #492)."
        )
    stops = [(date.fromisoformat(stop["to"]), stop["amount"])
             for stop in (base_stops or [])]
    if sum(amount for _, amount in stops) > base_amount:
        raise ValueError(
            f"The jobs in people[].incomes[] that have an end date pay "
            f"{sum(a for _, a in stops)} a year, more than the {base_amount} a year this "
            f"projection pays for all the jobs. An income scenario in decisions.income[] "
            f"may state a lower amount for the same person (issue #517)."
        )

    remaining_days = days_in_year - covered_days
    if remaining_days > 0:
        growth = (1 + salary_growth) ** year_index
        base_this_year = base_amount * growth * (remaining_days / days_in_year)
        for start_from, amount in starts:
            # Uncovered days of this year before the part started: it is not
            # paid on them.
            cut = min(max(start_from, year_start), year_end)
            before = (cut - year_start).days - sum(
                (min(end, cut) - begin).days for begin, end in covered if begin < cut)
            base_this_year -= amount * growth * before / days_in_year
        for stop_to, amount in stops:
            # Uncovered days of this year on and after the part ended: it is
            # not paid on them.
            cut = min(max(stop_to, year_start), year_end)
            after = (year_end - cut).days - sum(
                (end - max(begin, cut)).days for begin, end in covered if end > cut)
            base_this_year -= amount * growth * after / days_in_year
        total_income += base_this_year
        earned_income += base_this_year  # base income is employment

    return total_income, earned_income


def _self_employment_income_for_year(base_amount: float, segments: Optional[List[Dict]],
                                      calendar_year: int, salary_growth: float,
                                      year_index: int) -> float:
    """Issue #978: the year's SELF-EMPLOYMENT income for ONE family member.

    The fold's tax path already reads the year's total income via
    :func:`_income_components_for_year`; this companion extracts the slice of
    it that came from ``segments`` whose ``kind == 'self_employment'``
    (DP#1: the source of truth is the stored dated window, never a flat whole-
    horizon flag). That slice is the base for the mandatory Quebec self-employed
    contribution stack (QPP both halves + QPIP self-employed + the individual
    Health Services Fund) the working-phase cash flow must charge (#978).

    Issue #980 (T2125): the base is the segment's NET business income (gross
    fees - ``expenses_annual``), via :func:`self_employment_net_amount` --
    the SAME net the tax path and RRSP-room accrual read -- so the stack is a
    percentage of NET, not gross (expenses reduce the QPP/QPIP/HSF base too).
    One spelling of the net, not three (DP#9).

    Day-blended the SAME way ``_income_components_for_year`` blends total/
    earned income, so a mid-year transition (employee Jan-Aug, self-employed
    Sep-Dec) charges the stack on only the self-employed days, not a full year
    -- exactly the coarsening DP#1 warns against. The base salary-grown income
    is EMPLOYMENT income (the engine's pre-#674 default), so it contributes 0
    to this slice: a member with no ``kind == 'self_employment'`` segment has
    $0 self-employment income, and the contribution stack is a strict no-op for
    them (DP#32 absence-safe -- a missing input does not silently invent a
    premium; it produces zero, the value an employee's stack is).

    Pure function (DP#3): same inputs → same output.
    """
    from datetime import date

    year_start = date(calendar_year, 1, 1)
    year_end = date(calendar_year + 1, 1, 1)
    days_in_year = (year_end - year_start).days

    self_emp_income = 0.0
    for seg in (segments or []):
        if seg.get("kind") != "self_employment":
            continue
        seg_from = date.fromisoformat(seg["from"])
        seg_to = date.fromisoformat(seg["to"]) if seg.get("to") else None
        overlap_start = max(seg_from, year_start)
        overlap_end = min(seg_to, year_end) if seg_to is not None else year_end
        if overlap_end <= overlap_start:
            continue
        days = (overlap_end - overlap_start).days
        fraction = days / days_in_year
        # Issue #980 (T2125): the contribution-stack base is NET business
        # income (gross fees - expenses_annual), the SAME net the tax path
        # and RRSP-room accrual read via self_employment_net_amount above --
        # one spelling, not three (DP#9). Expenses reduce the QPP/QPIP/HSF
        # base too: the stack is a percentage of net, not gross.
        self_emp_income += self_employment_net_amount(seg) * fraction

    # The base salary-grown income (the portion of the year no segment covers)
    # is employment income -- it contributes 0 to self-employment income.
    return self_emp_income


def _income_shock_active_for_year(base_amount: float, segments: Optional[List[Dict]],
                                  calendar_year: int, salary_growth: float,
                                  year_index: int,
                                  base_starts: Optional[List[Dict]] = None,
                                  base_stops: Optional[List[Dict]] = None,
                                  business_change: float = 0.0) -> bool:
    """Issue #761: True when a dated override ACTIVE this
    calendar year reduces this member's income BELOW the no-override baseline
    -- i.e. a job-loss / salary-cut shock, the scenario ``decisions.income[]``
    exists to model.

    The detection is *behavioural*, not structural: a segment whose ``kind`` is
    ``ei`` or whose ``amount`` is below the grown base salary reads as a
    reduction; a ``p1_promotion`` override (amount ABOVE baseline) does NOT,
    because a raise is not a shock that forces a household to cut discretionary
    spending. Concretely, ``_income_components_for_year`` blends the segment
    amount over the covered days and the grown base over the rest, so the
    year's total is below the full-year baseline exactly when an active
    segment's amount is below the grown base for the covered fraction -- which
    is the precise definition of "income reduced by an override this year."

    A year with no segments at all (the baseline / no-shock scenario) returns
    False -- discretionary compression never fires without a dated shock, so a
    contract that declares a split but runs a no-shock scenario reproduces
    today's numbers byte-for-byte (the DP#32/no-op property #761 requires).

    Issue #492: ``base_starts`` reaches BOTH
    sides of the comparison. The no-override baseline is what the fold pays
    without segments, so for an income that started this year it is the
    prorated salary, not the full annual rate; the actual figure is what the
    fold pays with the segments. Passing it to one side only would compare a
    prorated figure with an unprorated one: every part-year starter with any
    override would read as a shock, even a raise. Without starts the baseline
    is ``base_amount * (1 + salary_growth) ** year_index``, as before.

    Issue #599: ``business_change`` is what the overrides take away from the person's
    businesses this year, a negative amount. The rest of a business is in neither side.
    """
    if not segments:
        return False
    # Issue #517: ``base_stops`` reaches both sides for the same reason: a
    # declared end of employment is the baseline, not a shock.
    if base_starts or base_stops:
        baseline, _ = _income_components_for_year(
            base_amount, None, calendar_year, salary_growth, year_index,
            base_starts=base_starts, base_stops=base_stops)
    else:
        baseline = base_amount * (1 + salary_growth) ** year_index
    actual, _ = _income_components_for_year(
        base_amount, segments, calendar_year, salary_growth, year_index,
        base_starts=base_starts, base_stops=base_stops)
    return actual + business_change < baseline - 1e-6


def _ended_employment_income_for_year(ended: Optional[List[Dict]],
                                      calendar_year: int) -> float:
    """Issue #514: the year's pay from ``PayByState.ended`` -- the
    employment incomes that ended before ``as_of`` in the ``as_of`` year.

    Each entry is an annual rate over ``[from, to)``; it is paid by day count
    on the days that window shares with ``calendar_year``. These incomes are
    not part of the base scalar, so the sum is added to the base and the
    segments rather than blended with them. No growth applies: the rate is
    the one declared for that window. Pure function (DP#3).
    """
    return _paid_by_day_count(ended or [], calendar_year)


def _paid_by_day_count(entries: List[Dict], calendar_year: int) -> float:
    """Each entry's annual ``amount`` over ``[from, to)`` (``to`` None =
    open-ended), paid by day count on the days it shares with
    ``calendar_year``. Pure function (DP#3)."""
    from datetime import date

    year_start = date(calendar_year, 1, 1)
    year_end = date(calendar_year + 1, 1, 1)
    days_in_year = (year_end - year_start).days
    total = 0.0
    for entry in entries:
        start = max(date.fromisoformat(entry["from"]), year_start)
        end = (min(date.fromisoformat(entry["to"]), year_end)
               if entry["to"] else year_end)
        if end > start:
            total += entry["amount"] * (end - start).days / days_in_year
    return total


def _tax_free_income_for_year(segments: Optional[List[Dict]],
                              calendar_year: int) -> float:
    """Issue #516: the year's pay from segments declared ``taxable: False``
    (a disability benefit whose premium the employee paid, ITA s.6(1)(f)),
    by day count over the days each shares with ``calendar_year``.

    ``_income_components_for_year`` lets these segments cover their days and
    counts none of their amount as taxable income; this is the amount, which
    the folds add to after-tax income. Pure function (DP#3).
    """
    return _paid_by_day_count(
        [seg for seg in (segments or []) if seg.get("taxable") is False],
        calendar_year)


class PayByState(NamedTuple):
    """A member's income streams, sorted by how the year's pay reads them."""
    replacing: List[Dict]   # paid instead of the salaries, on their own dates
    starts: List[Dict]      # parts of the base salary that began in the first year
    stops: List[Dict]       # parts of the base salary that end
    ended: List[Dict]       # jobs over before the snapshot, in its year
    businesses: List[Dict]  # self-employment, paid beside the salaries, net of expenses


def pay_by_state(member: Dict, first_year: int) -> PayByState:
    """Sort ``member['incomes']`` and ``member['income_overrides']`` (both optional).

    ``incomes`` has one entry per declared income: ``id``, ``kind``, ``amount``,
    ``expenses_annual``, ``from`` and ``to``, with ``at_snapshot``.
    ``income_overrides`` has what a scenario or a disability puts in their place, with the
    ``income_id`` that a scenario names.

    ``at_snapshot`` keeps wrong results that later changes remove. It is ``held``, ``later``
    or ``ended``. A ``later`` job replaces all of the person's salaries, where it should add
    to them (#618), and never grows (#619). The held jobs are summed in ``gross_income``,
    which a scenario comparison can overwrite (#618).
    """
    incomes = [i for i in member.get('incomes', []) if i['kind'] == 'employment']
    held = [i for i in incomes if i['at_snapshot'] == 'held']
    return PayByState(
        # An override replaces all the salaries too, not only the one it names (#618).
        replacing=sorted([i for i in incomes if i['at_snapshot'] == 'later']
                         + member.get('income_overrides', []), key=lambda i: i['from']),
        starts=[i for i in held if i['from'] > f'{first_year}-01-01'],
        stops=[i for i in held if i['to']],
        ended=[i for i in incomes if i['at_snapshot'] == 'ended'],
        businesses=[{**i, 'amount': self_employment_net_amount(i), 'expenses_annual': None}
                    for i in member.get('incomes', []) if i['kind'] == 'self_employment'],
    )


def with_income_overrides(member: Dict, overrides: List[Dict]) -> Dict:
    """``member`` with a scenario's overrides.

    The scenario also discards the jobs that start after the snapshot, which should stay
    in place (#618).
    """
    return {**member, 'income_overrides': overrides,
            'incomes': [i for i in member.get('incomes', [])
                        if not (i['kind'] == 'employment' and i['at_snapshot'] == 'later')]}


def with_flat_pay(member: Dict, amount: float) -> Dict:
    """``member`` paid ``amount`` a year in place of everything they earn at the snapshot.

    A scenario comparison states its pay this way: one amount, treated as a salary, for the
    whole projection (#618). The amount that is there already changes nothing.
    """
    if amount == member['gross_income']:
        return member
    return {**member, 'gross_income': amount,
            'incomes': [i for i in member.get('incomes', [])
                        if not (i['kind'] == 'self_employment' and i['at_snapshot'] == 'held')]}


def _days_replaced(work: Dict, overrides: List[Dict]) -> List[Dict]:
    """The parts of ``work`` that a scenario replaces: its overrides of the same income."""
    parts = []
    for seg in overrides:
        if seg.get('income_id') == work['id']:
            ends = [day for day in (work['to'], seg['to']) if day is not None]
            part = {**work, 'from': max(work['from'], seg['from']),
                    'to': min(ends) if ends else None}
            if part['to'] is None or part['from'] < part['to']:
                parts.append(part)
    return parts


def _business_income_for_year(businesses: List[Dict], overrides: List[Dict],
                              calendar_year: int, salary_growth: float,
                              year_index: int) -> Tuple[float, float]:
    """The year's net self-employment income of one person (#599), and the part of it that
    ``overrides`` took away, as a negative amount.

    Each business is paid by day count on its own dates, beside the person's salaries. An
    override replaces only the business it names. Fees and expenses grow together, except
    in a business that starts after the snapshot, which never grows, like a job (#619).
    """
    paid = change = 0.0
    for work in businesses:
        growth = 1 if work['at_snapshot'] == 'later' else (1 + salary_growth) ** year_index
        replaced = growth * _paid_by_day_count(_days_replaced(work, overrides), calendar_year)
        paid += growth * _paid_by_day_count([work], calendar_year) - replaced
        change -= replaced
    return paid, change


class MemberYearIncome(NamedTuple):
    """One member's income figures for one calendar year (issue #492)."""
    income: float           # taxable: segments + the base on uncovered days
    earned: float           # the RRSP-room base (ITA s.146(1) kinds only)
    self_employment: float  # the #978 contribution-stack base, net of expenses
    shock: bool             # #761: an override pays less than the baseline
    tax_free: float         # #516: tax-free benefits, added after tax


def member_year_income(base_amount: float, member: Dict, calendar_year: int,
                        salary_growth: float, year_index: int) -> MemberYearIncome:
    """Issue #492: every income figure the folds read for one member and one
    year, from one place.

    The yearly fold (``simulate_year``) and the monthly fold
    (``FamilySimulation._run_monthly``) both need the member's taxable and
    earned income, the self-employment slice and the shock flag. Each of them
    used to call the four readers itself, so a new input (such as
    a start date) had to be threaded through two copies, and a reader
    missed in one copy left the two folds disagreeing. Both now call this.

    ``member`` is the member's config dict, with the two lists of ``pay_by_state``.
    ``base_amount`` is their pay at the snapshot, businesses included (``gross_income``).
    """
    base = pay_by_state(member, calendar_year - year_index)
    base_amount -= sum(i['amount'] for i in base.businesses if i['at_snapshot'] == 'held')
    segments, starts, stops = base.replacing, base.starts, base.stops
    income, earned = _income_components_for_year(
        base_amount, segments, calendar_year, salary_growth, year_index,
        base_starts=starts, base_stops=stops)
    # Issue #514: employment that ended earlier in the as_of year is paid on
    # its own days, on top of the base; it is employment, so it is earned.
    ended = _ended_employment_income_for_year(base.ended, calendar_year)
    income += ended
    earned += ended
    # Issue #599: a business is paid on its own dates too, beside the salaries.
    business, business_change = _business_income_for_year(
        base.businesses, member.get('income_overrides', []), calendar_year,
        salary_growth, year_index)
    income += business
    earned += business
    return MemberYearIncome(
        income=income,
        earned=earned,
        self_employment=_self_employment_income_for_year(
            base_amount, segments, calendar_year, salary_growth, year_index) + business,
        shock=_income_shock_active_for_year(
            base_amount, segments, calendar_year, salary_growth, year_index,
            base_starts=starts, base_stops=stops, business_change=business_change),
        tax_free=_tax_free_income_for_year(segments, calendar_year),
    )


def with_pension_estimates(config: SimulationConfig) -> SimulationConfig:
    """``config`` with each QPP or CPP pension estimated for this plan (#830, #832).

    Each compared plan has its own retirement age and salary. So the estimate counts what
    this projection pays the person for work, from the first projected year until the
    retirement age or 65, after the earnings the document declares (``cpp_estimate_from``).
    An amount from a statement, and a pension already paid, have no such facts and are left
    alone. Pure (DP#3): the loaded ``config`` isn't changed.
    """
    if not any('cpp_estimate_from' in m for m in config.family_members):
        return config
    # DP#25: the plans' rules live in the jurisdiction module, imported lazily.
    from countries.canada.cpp_estimator import estimate_with_pay
    from countries.canada.retirement_transition import (
        is_retired, DEFAULT_RETIREMENT_AGE,
    )
    members = []
    for member in config.family_members:
        if 'cpp_estimate_from' in member:
            facts = member['cpp_estimate_from']
            born, start = member['birth_year'], config.start_year
            age = member.get('retirement_age', DEFAULT_RETIREMENT_AGE)
            pay = {
                year: member_year_income(member['gross_income'], member, year,
                                          config.salary_growth, year - start).earned
                for year in range(start, born + 66) if not is_retired(born, age, year)}
            member = {**member, 'cpp_monthly_estimated': estimate_with_pay(facts, pay)}
        members.append(member)
    return replace(config, family_members=members)
