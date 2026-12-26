"""The best RRSP deduction schedule for declared contributions (issue #488).

An RRSP contribution's deduction need not be claimed in the year it is made:
the unclaimed amount carries forward indefinitely (ITA s.146(5), Schedule 7)
and can be claimed in any later year. The question a household with a lump-sum
contribution actually asks is therefore not "deduct now or later?" but "in
which year(s), and how much in each, so that the tax saved is greatest?".

:func:`best_deduction_schedule` answers it as a pure function (DP#3) over the
contributor's projected income path -- the per-year taxable income the engine
values that contributor's RRSP deduction against, and what each dollar deducted
that year saves, as brackets: from the return in a working year (#325) --
recorded by the run itself on ``YearResult.rrsp_deduction_base``. Nothing here
recomputes income or tax rules; it only allocates the pool across the path.

The allocation
--------------
Deducting ``d`` from income ``I`` saves ``tax(I) - tax(I - d)``, a
piecewise-linear function of ``d`` (the first dollar comes off the top
bracket). It's concave, except for a worker whose age credit shrinks with
income: two ways to offer those bands are then tried, and the best one is kept.
Each year therefore offers a stack of bands, one per bracket between the floor
and ``I``, each worth its bracket's rate per dollar. A contribution can be
claimed only from its contribution year on, which bounds the claims made up to
any year ``t`` by what was contributed up to ``t``. Taking bands in
descending rate order (earliest year first on a tie), each as large as that
bound still allows, is optimal for this structure (a separable concave
objective over release-date constraints).

The floor follows the run's strategy, exactly as the engine's own claim does.
A deduct-later run is floored at ``SimulationConfig.deduct_later_bracket_target``
(the strategy's declared target: income it does not want deducted below). A
deduct-now run, or a deduct-later run with no declared target, is floored at
the lowest taxed income, below which a deduction saves nothing. The target is
a lever of ``decisions.contribution_strategy[]`` (null when ``deduct_later``
is false); the adapter lands the one declared value on a config-wide key, so
that key alone does not say whether this run uses it.

When the money is claimable (issue #522)
----------------------------------------
A contribution cannot be claimed before the tax year it was made in -- except
in the first 60 days of a year, which belong to the year before (ITA s.146(5)).
That rule is a property of the contribution's DATE, and
``countries.canada.rrsp_deduction`` computes the earliest legal year from it;
this module reads the year the adapter derived, so the rule has one home. The
opening ``people[].room.rrsp.undeducted_contributions`` position obeys it in
``_opening_position``: a dated position enters the pool from its own earliest
year, and an UNDATED one (a bare amount, the shape #286 introduced) enters from
the projection's first year -- an assumption, so every surface that prints the
schedule says so and names the field that would settle it (DP#32: a figure
obtained by silent assumption is the defect, not a detail).

What it does not do -- said on every surface that prints it
-----------------------------------------------------------
* It maximises the NOMINAL (undiscounted) tax saved. A dollar of tax saved in
  a later year is counted at par.
* The income path is the engine's projection for the run; it already includes
  retirement income once a member retires.
* It treats the declared contributions and the contributor's opening
  undeducted position as the only deductions against that path. RRSP
  contributions made by the modelled savings flow are deducted by the engine's
  own policy and also use the same income; their total is reported beside the
  schedule (``savings_flow_rrsp``) so the overlap is visible.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from rrsp_ledger import lowest_taxed_floor
from tax_calculator import deduction_value, useful_brackets

#: Below this a residual is float noise, not money (matches rrsp_ledger).
_EPS = 1e-6

#: The ledger roles each contributor's deductions are claimed under.
_ROLES = {'primary': ('primary', 'spousal'), 'spouse': ('spouse',)}
_SLOTS = {'primary': ('primary_rrsp', 'spousal_rrsp'), 'spouse': ('spouse_rrsp',)}


def _bands(income: float, floor: float, brackets: List[Dict]) -> List[tuple]:
    """``(rate, width)`` for each positive-rate bracket slice of (floor, income].

    The first dollar deducted comes off the top. When a lower band saves more than the one
    above it, the two are offered as one, at their average rate: the lower one can't be
    claimed alone. It happens to a worker whose age credit shrinks with income.
    """
    out = []
    for b in brackets:
        upper = b['max'] if b['max'] else float('inf')
        lo = max(floor, b['min'])
        hi = min(income, upper)
        if hi > lo and b['rate'] > 0:
            out.append((b['rate'], hi - lo))
    merged = []
    for rate, width in reversed(out):
        while merged and merged[-1][0] < rate:
            above, above_width = merged.pop()
            rate = (rate * width + above * above_width) / (width + above_width)
            width += above_width
        merged.append((rate, width))
    return merged[::-1]


def _capped_bands(income: float, floor: float, brackets: List[Dict]) -> List[tuple]:
    """The same bands, each one at the lowest rate found from the top down to it."""
    out, lowest = [], float('inf')
    for b in reversed(brackets):
        lo = max(floor, b['min'])
        hi = min(income, b['max'] or float('inf'))
        if hi > lo and b['rate'] > 0:
            lowest = min(lowest, b['rate'])
            out.append((lowest, hi - lo))
    return out[::-1]


def best_deduction_schedule(pool: List[Dict], path: List[Dict],
                            bracket_target: float) -> Dict:
    """The claim schedule that maximises the nominal tax saved.

    Args:
        pool: ``{'amount', 'available_from'}`` per contribution, the latter a
            0-based index into ``path`` (an opening position is 0).
        path: per projection year, ``{'income', 'brackets'}``.
        bracket_target: income floor below which nothing is deducted; ``<= 0``
            means the lowest taxed income of each year's brackets.

    Returns ``{'claims': [{'index', 'amount', 'tax_saved'}...], 'tax_saved',
    'claimed', 'unclaimed'}`` -- ``unclaimed`` is what no year of the path can
    absorb above the floor, still carried forward at the horizon.
    """
    n = len(path)
    if n == 0:
        raise ValueError("best_deduction_schedule: empty income path (DP#32).")
    released = [0.0] * n
    for p in pool:
        if not 0 <= p['available_from'] < n:
            raise ValueError(
                f"best_deduction_schedule: a contribution is available from "
                f"index {p['available_from']}, outside the {n}-year path (DP#32).")
        released[p['available_from']] += p['amount']
    cum_released = []
    acc = 0.0
    for r in released:
        acc += r
        cum_released.append(acc)

    floors = [bracket_target if bracket_target > 0
              else lowest_taxed_floor(y['brackets']) for y in path]

    def allocate(offered):
        bands = []
        for i, y in enumerate(path):
            for rate, width in offered(y['income'], floors[i], y['brackets']):
                # Rounded, so that two years taxed alike tie and the earliest comes first.
                bands.append((-round(rate, 6), i, width))
        bands.sort()
        claimed = [0.0] * n
        cum_claimed = [0.0] * n
        for _neg_rate, i, width in bands:
            headroom = min(cum_released[t] - cum_claimed[t] for t in range(i, n))
            x = min(width, headroom)
            if x <= _EPS:
                continue
            claimed[i] += x
            for t in range(i, n):
                cum_claimed[t] += x
        return _priced(claimed, path, acc)

    # Where a lower band saves more than the one above it, the merged band promises too much to
    # a claim that takes only a part of it, and the capped one too little. The best of the two
    # is kept. In every other year, they are the same.
    merged, capped = allocate(_bands), allocate(_capped_bands)
    return capped if capped['tax_saved'] > merged['tax_saved'] + _EPS else merged


def claim_as_available(pool: List[Dict], path: List[Dict],
                       bracket_target: float) -> Dict:
    """The reference schedule: claim everything as soon as it is available,
    each year down to the same floor -- what a contributor who never defers
    would get. Same return shape as :func:`best_deduction_schedule`."""
    n = len(path)
    released = [0.0] * n
    for p in pool:
        released[p['available_from']] += p['amount']
    claimed = [0.0] * n
    pending = 0.0
    for i, y in enumerate(path):
        pending += released[i]
        floor = (bracket_target if bracket_target > 0
                 else lowest_taxed_floor(y['brackets']))
        x = min(pending, max(0.0, y['income'] - floor))
        claimed[i] = x
        pending -= x
    return _priced(claimed, path, sum(released))


def _priced(claimed: List[float], path: List[Dict], total: float) -> Dict:
    claims = []
    saved = 0.0
    for i, amount in enumerate(claimed):
        if amount <= _EPS:
            continue
        value = deduction_value(path[i]['income'], amount, path[i]['brackets'])
        saved += value
        claims.append({'index': i, 'amount': amount, 'tax_saved': value})
    got = sum(c['amount'] for c in claims)
    return {'claims': claims, 'tax_saved': saved, 'claimed': got,
            'unclaimed': max(0.0, total - got)}


def summarize_deduction_schedule(config, results,
                                 deduct_later: bool) -> Optional[Dict]:
    """Per contributor, the best schedule for the run's declared RRSP
    contributions plus that contributor's opening undeducted position.

    ``deduct_later`` is the run's own flag (``FamilySimulation.deduct_later``).
    It decides the floor, as it decides the engine's claim: the bracket target
    only for a deduct-later run, the lowest taxed income otherwise.

    ``None`` when the household declared no RRSP one-off contribution and no
    claim schedule on its opening position -- absence is absence (DP#32).
    Raises ``KeyError`` when contributions are declared but the run did not
    record its income path (a caller that did not fold the engine's annual
    step), never schedules against a zero income.

    Issue #531: when the opening position declares its own ``deduction_schedule``
    the household has FIXED that split, so it is not money the solver may move:
    it leaves the ``best``/``claim_as_available`` pool, joins the fixed claims
    ``as_declared`` values, and is reported as ``opening_declared_claims``. The
    optimizer's ``best`` then answers the narrower question -- what to do with
    the OTHER declared contributions -- and every surface that prints it says
    the opening split was the household's.
    """
    declared = [c for c in config.registered_contributions if c['plan'] == 'rrsp']
    start = config.start_year
    n = len(results)
    if not declared and not any(
            config.member_by_role(role, {}).get('rrsp_undeducted_claims')
            for role in _ROLES):
        return None
    path_by_role = {
        role: [{'income': r.rrsp_deduction_base[role],
                'brackets': r.rrsp_deduction_base['brackets'][role]} for r in results]
        for role in _ROLES}
    target = config.deduct_later_bracket_target if deduct_later else 0.0
    out: Dict[str, Dict] = {}
    for role, ledger_roles in _ROLES.items():
        member = config.member_by_role(role, {})
        mine = [c for c in declared if c['role'] in ledger_roles]
        opening = member.get('rrsp_undeducted_contributions')
        # DP#32: 'absent' is the default (no schedule declared), so the
        # key is read with a default rather than an `or` that would also
        # swallow a present-but-empty declaration.
        opening_claims = member.get('rrsp_undeducted_claims', ())
        if not mine and not opening_claims:
            continue
        pool = [{'amount': c['amount'], 'available_from': c['year'] - start}
                for c in mine]
        # Issue #495: a scheduled contribution's claims are fixed by the
        # household; every other declared contribution is claimed as soon as
        # its election allows, on the income those fixed claims leave.
        declared_pool = [{'amount': c['amount'],
                          'available_from': c['deduct_from_year'] - start}
                         for c in mine if 'claims' not in c]
        fixed = [0.0] * n
        for c in mine:
            for claim in c.get('claims', ()):
                fixed[_claim_index(role, claim['year'], start, n)] += (
                    claim['amount'])
        # Issue #531: the household's own split of the opening position is a
        # fixed election too, so it joins ``fixed`` and leaves the pools.
        opening_position = None
        if opening:
            opening_position = _opening_position(
                role, opening, member.get('rrsp_undeducted_contributed_on'),
                member.get('rrsp_undeducted_first_deduction_year'),
                start, n)
            if not opening_claims:
                pool.append({'amount': opening,
                             'available_from':
                                 opening_position['available_from']})
                declared_pool.append({'amount': opening,
                                      'available_from':
                                          opening_position['available_from']})
        for claim in opening_claims:
            fixed[_claim_index(role, claim['year'], start, n)] += claim['amount']
        # A deduct_from beyond the projection is carried past the horizon by
        # the household's own election: clip it out of the as-declared pool
        # and report it as unclaimed there.
        beyond = sum(p['amount'] for p in declared_pool if p['available_from'] >= n)
        declared_pool = [p for p in declared_pool if p['available_from'] < n]
        # A claim that the household fixed is priced whole. Every other one stops where a
        # deduction saves nothing, as the engine's does.
        whole = path_by_role[role]
        path = [{**y, 'brackets': useful_brackets(y['income'], y['brackets'])} for y in whole]
        # Issue #531: with every claim fixed by the household, there is nothing
        # for the solver to schedule, and a "best" of $0 beside a fixed
        # schedule reads as a loss the household cannot avoid. Say instead that
        # nothing is free to move.
        free = bool(pool)
        best = best_deduction_schedule(pool, path, target) if free else None
        asap = claim_as_available(pool, path, target) if free else None
        as_declared = _as_declared(declared_pool, fixed, whole, path, target)
        as_declared['unclaimed'] += beyond
        declared_total = sum(c['amount'] for c in mine)
        savings_flow = sum(r.contributions[slot]
                           for r in results for slot in _SLOTS[role]) - declared_total
        out[role] = {
            'contributions': [{'id': c['id'], 'year': c['year'],
                               'amount': c['amount'],
                               'deduct_from_year': c['deduct_from_year'],
                               **({'claims': c['claims']} if 'claims' in c else {})}
                              for c in mine],
            'opening_undeducted': opening if opening else 0.0,
            # Issue #522: WHICH year the opening position may first absorb a
            # deduction, and whether the engine had to assume it. Every surface
            # that prints the schedule prints both (render_deduction_schedule).
            'opening_contributed_on': (opening_position['contributed_on']
                                       if opening_position else None),
            'opening_first_deduction_year': (opening_position['first_year']
                                             if opening_position else None),
            'opening_date_assumed': (opening_position['date_assumed']
                                     if opening_position else None),
            # Issue #531: the split the household fixed for the opening
            # position, or None when the solver is free to choose it.
            'opening_declared_claims': ([{'year': c['year'],
                                          'amount': c['amount']}
                                         for c in opening_claims]
                                        if opening_claims else None),
            'floor': ('deduct_later_bracket_target' if target > 0
                      else 'lowest_taxed_income'),
            'bracket_target': target,
            'best': _with_years(best, start) if free else None,
            'claim_as_available': _with_years(asap, start) if free else None,
            'as_declared': _with_years(as_declared, start),
            'gain_vs_claim_as_available': ((best['tax_saved'] - asap['tax_saved'])
                                           if free else None),
            'gain_vs_as_declared': ((best['tax_saved'] - as_declared['tax_saved'])
                                    if free else None),
            'savings_flow_rrsp': max(0.0, savings_flow),
        }
    return out


def _claim_index(role: str, year: int, start: int, years: int) -> int:
    """The 0-based projection index a declared claim year stands for.

    Raises ``ValueError`` when the year falls outside the projection: the
    engine refuses such a claim when it seeds the ledger (#531), and a caller
    that asks the schedule for the same year without folding the engine must
    not get an ``IndexError`` (or, worse, a silent wrap) instead (DP#32).
    """
    index = year - start
    if not 0 <= index < years:
        raise ValueError(
            f"the {role} deduction schedule claims in {year}, outside the "
            f"projection {start}-{start + years - 1}; that slice would never "
            f"be claimed (issue #531, DP#32).")
    return index


def _opening_position(role: str, amount: float, contributed_on: Optional[str],
                      first_deduction_year: Optional[int], start: int,
                      years: int) -> Dict:
    """The opening undeducted position as the scheduler may claim it (#522).

    Returns ``available_from`` (the pool index the solver may first claim from),
    ``first_year`` (the calendar year that index stands for), ``contributed_on``
    and ``date_assumed``.

    Dated: the position is available from the year the adapter derived as its
    first legal claim year (``rrsp_undeducted_first_deduction_year``), clamped
    up to the projection's first year -- a contribution made BEFORE the
    projection may still be claimed in it, because the carry-forward runs
    forwards. A first legal year after the projection's last year is refused:
    the schedule would silently drop the money (DP#32), or, worse, claim it in
    a year its own date forbids.

    Undated: the projection's first year, which is an ASSUMPTION -- the caller
    carries ``date_assumed`` onto the output, and the renderer states it.
    """
    if contributed_on is None:
        return {'available_from': 0, 'first_year': start,
                'contributed_on': None, 'date_assumed': True}
    if first_deduction_year is None:
        raise ValueError(
            f"the {role} opening undeducted RRSP position carries "
            f"contributed_on={contributed_on!r} but no "
            f"rrsp_undeducted_first_deduction_year, so the earliest year it may "
            f"be claimed in is unknown. The adapter derives it from the date "
            f"(issue #522); a config built by hand must too, rather than let "
            f"the schedule claim the money earlier than its own date allows.")
    index = first_deduction_year - start
    if index >= years:
        raise ValueError(
            f"the {role} opening undeducted RRSP position of ${amount:,.2f} was "
            f"contributed on {contributed_on} and is first deductible in "
            f"{first_deduction_year}, after the projection's last year "
            f"({start + years - 1}). Claiming it earlier would contradict its "
            f"date, and the schedule would otherwise report it as carried "
            f"forever without saying so (issue #522, DP#32).")
    return {'available_from': max(0, index), 'first_year': first_deduction_year,
            'contributed_on': contributed_on, 'date_assumed': False}


def _as_declared(pool: List[Dict], fixed: List[float], whole: List[Dict], path: List[Dict],
                 bracket_target: float) -> Dict:
    """The schedule as the household declared it (issue #495): the fixed
    per-year claims of scheduled contributions, valued first against each
    year's income, plus every other pooled amount claimed as soon as
    available on the income left. ``whole`` prices the first, ``path`` the rest.
    Same return shape as :func:`best_deduction_schedule`."""
    left = [dict(y, income=y['income'] - f) for y, f in zip(path, fixed)]
    rest = claim_as_available(pool, left, bracket_target)
    rest_by_index = {c['index']: c for c in rest['claims']}
    claims = []
    for i, f in enumerate(fixed):
        r = rest_by_index.get(i)
        amount = f + (r['amount'] if r else 0.0)
        if amount <= _EPS:
            continue
        saved = (deduction_value(whole[i]['income'], f, whole[i]['brackets'])
                 + (r['tax_saved'] if r else 0.0))
        claims.append({'index': i, 'amount': amount, 'tax_saved': saved})
    return {'claims': claims, 'tax_saved': sum(c['tax_saved'] for c in claims),
            'claimed': sum(c['amount'] for c in claims),
            'unclaimed': rest['unclaimed']}


def _with_years(schedule: Dict, start: int) -> Dict:
    schedule = dict(schedule)
    schedule['claims'] = [{'year': start + c['index'], 'amount': c['amount'],
                           'tax_saved': c['tax_saved']}
                          for c in schedule['claims']]
    return schedule


def render_deduction_schedule(summary: Optional[Dict]) -> List[str]:
    """Plain-text lines for the CLI and the Markdown report; ``[]`` when there
    is nothing to schedule."""
    if not summary:
        return []
    lines = ["BEST RRSP DEDUCTION SCHEDULE (declared contributions and "
             "opening position, issues #488/#531)"]
    for role, s in summary.items():
        lines.append(f"  {role}:")
        for c in s['contributions']:
            if 'claims' in c:
                when = 'deduction scheduled: ' + '; '.join(
                    f"{k['year']} ${k['amount']:,.0f}" for k in c['claims'])
            elif c['deduct_from_year'] == c['year']:
                when = 'claimed from the contribution year'
            else:
                when = f"deduction deferred to {c['deduct_from_year']}"
            lines.append(f"    contribution {c['id']}: ${c['amount']:,.0f} in "
                         f"{c['year']} ({when})")
        if s['opening_undeducted']:
            opening = (f"    opening undeducted position: "
                       f"${s['opening_undeducted']:,.0f}")
            if s['opening_date_assumed']:
                lines.append(
                    f"{opening} (no contributed_on declared: ASSUMED first "
                    f"deductible in {s['opening_first_deduction_year']}, the "
                    f"projection's first year -- declare "
                    f"room.rrsp.undeducted_contributions.contributed_on to fix "
                    f"which year absorbs it; issue #522)")
            else:
                lines.append(
                    f"{opening} (contributed {s['opening_contributed_on']}; "
                    f"first deductible in {s['opening_first_deduction_year']})")
            if s['opening_declared_claims']:
                # Issue #531: the household fixed this split, so the best
                # schedule below is about the OTHER contributions only.
                lines.append(
                    "      deduction split declared by the household: "
                    + '; '.join(f"{c['year']} ${c['amount']:,.0f}"
                                for c in s['opening_declared_claims'])
                    + " (claimed exactly there; the best schedule below "
                      "covers the remaining declared contributions)")
        floor = (f"${s['bracket_target']:,.0f} (deduct_later_bracket_target)"
                 if s['floor'] == 'deduct_later_bracket_target'
                 else "the lowest taxed income")
        lines.append(f"    floor: never deduct below {floor}")
        best = s['best']
        if best is None:
            lines.append("    no contribution is free to schedule: every "
                         "claim is the household's own election")
            lines.append(f"    tax saved as declared: "
                         f"${s['as_declared']['tax_saved']:,.0f}")
        else:
            lines.append("    best schedule:")
            for c in best['claims']:
                lines.append(f"      {c['year']}: deduct ${c['amount']:,.0f} "
                             f"-> saves ${c['tax_saved']:,.0f}")
            if best['unclaimed'] > _EPS:
                lines.append(f"      still carried at the horizon: "
                             f"${best['unclaimed']:,.0f}")
            lines.append(f"    tax saved: best ${best['tax_saved']:,.0f}; "
                         f"as declared ${s['as_declared']['tax_saved']:,.0f}; "
                         f"claiming as soon as available "
                         f"${s['claim_as_available']['tax_saved']:,.0f}")
        if s['savings_flow_rrsp'] > _EPS:
            lines.append(f"    note: the modelled savings flow also contributes "
                         f"${s['savings_flow_rrsp']:,.0f} to this contributor's "
                         f"RRSP over the run; its deductions use the same "
                         f"income and are not part of this schedule")
    lines.append("  Nominal tax saved, undiscounted, against the run's projected "
                 "income; the refund itself reaches wealth only through a HELOC "
                 "paydown today (#306).")
    return lines
