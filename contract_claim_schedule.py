"""One validator for a declared RRSP deduction-claim schedule (issues #495, #531).

A household can fix the per-year split of an RRSP deduction in two places, and
both accept the same ``deduction_schedule`` of ``{year, amount}``:

* ``registered_contributions[].deduction_schedule`` -- a contribution not yet
  made, whose deduction the household elects to spread (#495);
* ``people[].room.rrsp.undeducted_contributions.deduction_schedule`` -- a
  contribution already made and not yet deducted (#531).

The rules are the same rules, so they live here once (DP#9). What differs is
what the caller can check, and each difference is a parameter:

* the EARLIEST claim year: the contribution's own year for a future
  contribution, or the first legal claim year its DATE allows for a position
  already made (the first-60-days window of ITA s.146(5), #522);
* the horizon: the registered path knows the projection's last year; the
  opening position's claim years are checked in the engine, which owns the
  projection;
* positivity: a slice must be positive money in both, but the opening path
  enforces it here while the registered path never needed to.

Every refusal names the field and the value, because each is one a household
could otherwise mistake for a booked schedule: a total that does not account
for the whole amount (never topped up or trimmed), a year listed twice (never
summed), a non-integer year (never truncated -- a fractional year would never
match the integer year ``claim_scheduled`` claims in), a year before the
earliest legal one, a year past the horizon, a non-positive or non-numeric
slice (DP#32).
"""

from __future__ import annotations

from typing import Any, Dict, List

from contract_errors import ContractAdaptationError

#: Half a cent: the tolerance the contract boundary uses for money sums, so a
#: float representation of the same dollars is not read as a difference.
CLAIM_SUM_EPSILON = 0.005


def validate_claim_slices(where: str, schedule: Any, total: float, *,
                          earliest_year: int, earliest_label: str,
                          horizon_end: int = None,
                          require_positive: bool = False,
                          total_label: str = 'the contribution') -> List[Dict[str, Any]]:
    """The household's fixed claim per tax year, validated, in year order.

    ``where`` names the declaration in every refusal. ``earliest_year`` is the
    first year a claim may land in, described by ``earliest_label`` for the
    message. ``horizon_end`` is the projection's last year when the caller knows
    it. ``require_positive`` refuses a zero slice (a zero claim is not a claim).
    ``total_label`` names ``total`` in the sum refusal.
    """
    if not isinstance(schedule, list) or not schedule:
        raise ContractAdaptationError(
            f"{where} declares deduction_schedule={schedule!r}; it must be a "
            f"non-empty list of {{year, amount}} (DP#32).")
    claims: List[Dict[str, Any]] = []
    seen: set = set()
    for slice_ in schedule:
        raw_year = slice_["year"]
        # An integer year, never a truncated one: `claim_scheduled` matches the
        # integer projection year, so 2026.5 would be booked as 2026 by a
        # truncating cast and never match by a strict one -- either way the
        # household's declared year has been silently changed (DP#32). A JSON
        # number may arrive as a float with no fractional part; that is the
        # same year, not a coercible one.
        if (isinstance(raw_year, bool)
                or not isinstance(raw_year, (int, float))
                or raw_year != int(raw_year)):
            raise ContractAdaptationError(
                f"{where}: deduction_schedule claims in {raw_year!r}, which is "
                f"not an integer year; claim_scheduled matches integer "
                f"projection years, so that slice would never be claimed "
                f"(DP#32).")
        year = int(raw_year)
        raw_amount = slice_["amount"]
        if (isinstance(raw_amount, bool)
                or not isinstance(raw_amount, (int, float))):
            raise ContractAdaptationError(
                f"{where}: deduction_schedule claims {raw_amount!r} in {year}, "
                f"which is not a number (DP#32).")
        claimed = float(raw_amount)
        if year in seen:
            raise ContractAdaptationError(
                f"{where}: deduction_schedule lists {year} more than once; the "
                f"slices are refused rather than summed (DP#32).")
        seen.add(year)
        if year < earliest_year:
            raise ContractAdaptationError(
                f"{where}: deduction_schedule claims in {year}, before "
                f"{earliest_label} {earliest_year}; a deduction cannot precede "
                f"the year it may be claimed in (DP#32).")
        if horizon_end is not None and year > horizon_end:
            raise ContractAdaptationError(
                f"{where}: deduction_schedule claims in {year}, after the "
                f"horizon's last year {horizon_end}; that slice would never be "
                f"claimed in the run (DP#32).")
        if require_positive and claimed <= 0:
            raise ContractAdaptationError(
                f"{where}: deduction_schedule claims {claimed:,.2f} in {year}; "
                f"a slice must be a positive amount, since a zero claim is not "
                f"a claim (DP#32).")
        claims.append({"year": year, "amount": claimed})
    summed = sum(c["amount"] for c in claims)
    if abs(summed - float(total)) > CLAIM_SUM_EPSILON:
        raise ContractAdaptationError(
            f"{where}: deduction_schedule amounts sum to {summed:,.2f}, but "
            f"{total_label} is {float(total):,.2f}. The slices must sum to the "
            f"whole; a difference is refused, never topped up or trimmed "
            f"(DP#32).")
    return sorted(claims, key=lambda c: c["year"])
