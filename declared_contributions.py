"""Declared one-off destination amounts in the fold (issues #488/#549).

``config.registered_contributions`` (mapped by ``contract_contributions``) is a
list of dated amounts, each explicitly funded from the year's savings or from
external cash. This module is the fold's one reading of it:

* :func:`declared_for_year` -- the year's amounts per allocation slot, the
  RRSP slices whose deduction the contributor deferred (each claimable from a
  later projection year, enforced by ``rrsp_ledger``), the RESP amounts by
  beneficiary, and the matching external inflow;
* :func:`check_declared_contributions_runnable` -- the run-level refusals the
  adapter cannot make (a contribution past the configured projection, and the
  monthly time step, which does not book them).

Pure functions over explicit inputs (DP#3).
"""

from __future__ import annotations

from typing import Dict, List, Tuple

#: Allocation slot each (plan, role) books into -- the keys of the
#: ``allocations`` dict ``simulate_year`` hands the pure step.
_SLOT = {
    ('rrsp', 'primary'): 'primary_rrsp',
    ('rrsp', 'spousal'): 'spousal_rrsp',
    ('rrsp', 'spouse'): 'spouse_rrsp',
    ('tfsa', 'primary'): 'primary_tfsa',
    ('tfsa', 'spouse'): 'spouse_tfsa',
    ('resp', 'household'): 'resp',
    ('non_reg', 'household'): 'non_reg',
}
SLOTS = tuple(_SLOT.values())


def declared_for_year(entries: List[Dict], sim_year: int,
                      start_year: int
                      ) -> Tuple[Dict[str, float], List[Dict], Dict[str, float], float]:
    """``(amounts_by_slot, deferred, resp_by_beneficiary, external_total)``.

    ``deferred`` lists ``{'role', 'amount', 'claimable_from'}`` for each RRSP
    contribution whose deduction was deferred, ``claimable_from`` being the
    0-based projection year of its ``deduct_from_year`` (the ledger's year
    convention). A scheduled contribution (issue #495) contributes one item
    per scheduled year, which also carries ``claim_in``, the projection year
    it must be claimed in exactly. ``resp_by_beneficiary`` is the year's named
    RESP amount per child, never split across siblings. ``external_total`` is
    the matching inflow from outside the modelled cash flow; a savings-funded
    entry contributes 0 to it because it is carved from savings instead. An
    unknown (plan, role) raises ``KeyError`` -- the adapter produces only the
    seven pairs above (DP#32)."""
    amounts = {slot: 0.0 for slot in SLOTS}
    deferred: List[Dict] = []
    resp_by_beneficiary: Dict[str, float] = {}
    external_total = 0.0
    for e in entries:
        if e['year'] != sim_year:
            continue
        amounts[_SLOT[(e['plan'], e['role'])]] += e['amount']
        if e['source'] == 'external':
            external_total += e['amount']
        elif e['source'] != 'savings':
            raise ValueError(
                f"registered_contributions[{e['id']!r}] has source "
                f"{e['source']!r}; only savings and external are priced "
                f"(#549, DP#32).")
        if e['plan'] == 'resp':
            beneficiary = e['beneficiary']
            resp_by_beneficiary[beneficiary] = (
                resp_by_beneficiary.get(beneficiary, 0.0) + e['amount'])
        if 'claims' in e:
            # Issue #495: a fixed claim per year -- one slice per year, each
            # claimable in, and claimed exactly in, that one projection year.
            for c in e['claims']:
                idx = c['year'] - start_year
                deferred.append({'role': e['role'], 'amount': c['amount'],
                                 'claimable_from': idx, 'claim_in': idx})
        elif e['plan'] == 'rrsp' and e['deduct_from_year'] > e['year']:
            deferred.append({'role': e['role'], 'amount': e['amount'],
                             'claimable_from': e['deduct_from_year'] - start_year})
    return amounts, deferred, resp_by_beneficiary, external_total


def check_declared_contributions_runnable(entries: List[Dict], start_year: int,
                                          projection_years: int,
                                          time_step: str) -> None:
    """Refuse a run that would silently drop a declared contribution."""
    if not entries:
        return
    if time_step == 'monthly':
        raise ValueError(
            "registered_contributions[] is booked by the annual fold only; the "
            "monthly time step would silently drop every declared contribution "
            "(issue #488, DP#32). Run with the annual time step.")
    last_year = start_year + projection_years - 1
    for e in entries:
        if not start_year <= e['year'] <= last_year:
            raise ValueError(
                f"registered_contributions[{e['id']!r}] is in {e['year']}, "
                f"outside the projection {start_year}-{last_year}; it would "
                f"never be booked (issue #488, DP#32).")
        for c in e.get('claims', ()):
            if not start_year <= c['year'] <= last_year:
                raise ValueError(
                    f"registered_contributions[{e['id']!r}] schedules a claim "
                    f"in {c['year']}, outside the projection "
                    f"{start_year}-{last_year}; that slice would never be "
                    f"claimed (issue #495, DP#32).")
