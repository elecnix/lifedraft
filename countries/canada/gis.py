"""The Guaranteed Income Supplement (GIS), for a pensioner with little income (#327).

The maximums are the government's, from its quarterly reports on the Canada Pension Plan
and Old Age Security, Table 5. A year is three times the sum of its four monthly amounts:
https://www.canada.ca/en/employment-social-development/programs/pensions/pension/statistics/2026-quarterly-october-december.html
and the same address for each quarter from January 2023.

The reports give the income at which the supplement and its top-up end, but not the rates
or the top-up's own maximum. Those are worked out here from the published incomes, and
they fit all 16 quarters: tests/test_issue_327_gis_amounts.py checks each one.

The official tables move in small steps of income, and this formula is smooth. A yearly
amount can differ from them by about 25.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

# Calendar year: one person, then each member of a couple who both get the OAS.
GIS_MAXIMUMS: Dict[int, Tuple[float, float]] = {
    2023: (12_478.56, 7_511.25),  # 1,026.96 1,032.10 1,043.45 1,057.01; 618.15 621.25 628.09 636.26
    2024: (12_872.25, 7_748.31),  # 1,065.47 1,065.47 1,072.93 1,086.88; 641.35 641.35 645.84 654.23
    2025: (13_130.82, 7_903.95),  # 1,086.88 1,086.88 1,097.75 1,105.43; 654.23 654.23 660.78 665.41
    2026: (13_441.98, 8_091.42),  # 1,108.74 1,109.85 1,123.17 1,138.90; 667.41 668.08 676.09 685.56
}

# The part of a maximum that isn't the top-up: 962.47 of the 1,138.90 a month of the end
# of 2026, and 635.58 of the 685.56. Worked out, to about 3 cents a month.
REGULAR_SHARE = {'single': 962.47 / 1_138.90, 'couple': 635.58 / 685.56}

# Income above which the top-up shrinks. The same in all 16 quarters, so not indexed.
TOP_UP_FLOOR = {'single': 2_000.0, 'couple': 4_000.0}

# Pay that doesn't count: the first 5,000, and half of the next 10,000. "Footnote 6" of
# the reports above, and the government's OAS toolkit:
# https://www.canada.ca/en/employment-social-development/programs/old-age-security/reports/oas-toolkit.html
WORK_EXEMPT_IN_FULL = 5_000.0
WORK_HALF_EXEMPT = 10_000.0


def work_income_that_counts(pay: float) -> float:
    """The part of one adult's yearly pay that lowers the supplement."""
    above = max(0.0, pay - WORK_EXEMPT_IN_FULL)
    return above - min(above, WORK_HALF_EXEMPT) / 2


ROLES = ('primary', 'spouse')


def income_by_adult(ws, allocations: dict) -> dict:
    """The household's income of the closed year, as next year's supplement needs it.

    ``net_income`` is that of the tax return, less the OAS and the GIS, so a TFSA
    withdrawal is left out, and the RRSP deduction and the interest that can be deducted
    are subtracted. Guide ISP-3550A, "C2 - C3: Income":
    https://catalogue.servicecanada.gc.ca/apps/EForms/pdf/en/ISP-3550A.pdf
    An emergency sale of savings isn't counted yet (#816).

    ``primary`` and ``spouse`` are what an estimate replaces if that adult stops working:
    the pay that counts and the forced RRIF and LIF payments. None for who had no pay.

    ``allocations`` holds each adult's pay, with the rent and the loan interest already in
    the taxable income.
    """
    counted = (ws.cpp_income + ws.pension_income + ws.lif_withdrawal + ws.drawdown_taxable
               + ws.heloc_servicing_taxable + ws.loan_prepayment_taxable
               + ws.other_taxable_income
               - ws.sm_interest_deduction - sum(c['amount'] for c in ws.deduction_claims))
    replaced = {}
    for role in ROLES:
        pay, other = _pay_and_other(allocations, role)
        counted += work_income_that_counts(pay) + other
        replaced[role] = (work_income_that_counts(pay) + ws.forced_minimums[role]
                          if pay > 0 else None)
    return {'net_income': counted, **replaced}


def _pay_and_other(allocations: dict, role: str) -> Tuple[float, float]:
    """One adult's pay, and the rest of the taxable income that ``allocations`` holds."""
    income = allocations.get(f'_{role}_income', 0.0)
    pay = allocations.get(f'_{role}_earned_income', income)
    return pay, allocations.get(f'_{role}_taxable_income', income) - pay


def income_after_a_retirement(actual: float, last: dict, this_year: dict) -> float:
    """``actual``, last year's income that counts, or the estimate when it is lower.

    An adult who stops working can ask that this year's pensions and RRIF payments replace
    last year's pay. The rest of last year's income stays. "Whichever is to your
    advantage", form ISP-3041:
    https://catalogue.servicecanada.gc.ca/apps/EForms/pdf/en/ISP-3041.pdf
    ``correction`` then settles the difference with the year's actual income.

    ``last`` comes from ``income_by_adult``. ``this_year`` holds the pensions and forced
    payments of each adult who is retired.
    """
    stopped = [role for role in this_year if last[role] is not None]
    # An RRSP deduction was taken on the pay, so it can't lower the pensions.
    kept = max(0.0, last['net_income'] - sum(last[role] for role in stopped))
    return min(actual, kept + sum(this_year[role] for role in stopped))


def correction(estimated: Optional[dict], this_year: float) -> float:
    """What the government still pays, or takes back when negative, the year after an estimate.

    "At the end of the year, we will recalculate your benefit based on the actual income you
    received", form ISP-3041, page 3 (#824). Last year's income stays the most that counts,
    because the form also says "whichever is to your advantage". The first year of a
    projection is settled too, on its own income: for someone retired for years, that is the
    best stand-in for last year's, which nobody declared.

    ``estimated`` holds what was ``paid``, last year's ``income`` (infinite in the first
    year), the number of
    ``pensioners`` and the ``terms`` of ``gis_benefit``. None when nothing was estimated.
    """
    if estimated is None:
        return 0.0
    due = gis_benefit(min(estimated['income'], this_year), **estimated['terms'])
    return estimated['pensioners'] * due - estimated['paid']


def income_known_in_january(allocations: dict, pensions: float, distributions: float) -> float:
    """Stands for the income of the year before the projection, which nobody declared.

    It uses this year's: pay, pensions, forced payments, net rent, and what savings pay on
    the balance of January 1. It reads no withdrawal that the supplement could change, and
    ``correction`` settles those the next year.
    """
    counted = pensions + distributions
    for role in ROLES:
        pay, other = _pay_and_other(allocations, role)
        counted += work_income_that_counts(pay) + other
    return max(0.0, counted)


def _maximums(year: int, oas_growth: float) -> Tuple[float, float]:
    if year in GIS_MAXIMUMS:
        return GIS_MAXIMUMS[year]
    last = max(GIS_MAXIMUMS)
    if year < last:
        raise ValueError(f"No GIS maximum for {year}: the table starts in {min(GIS_MAXIMUMS)}.")
    return GIS_MAXIMUMS[last][0] * oas_growth, GIS_MAXIMUMS[last][1] * oas_growth


def gis_benefit(income: float, *, year: int, spouse_on_oas: Optional[bool] = None,
                full_oas: float = 0.0, oas_growth: float = 1.0) -> float:
    """What one pensioner receives in ``year``.

    Args:
        income: last year's income that counts, of both spouses together. It holds
            neither the OAS nor the GIS.
        spouse_on_oas: None without a spouse, else whether the spouse gets the OAS too.
        full_oas: a full OAS pension for the year. Read only when the spouse gets none.
        oas_growth: how many times larger the OAS is than in the last published year.
            The GIS follows it in a later year, so neither grows without the other.
    """
    single, member = _maximums(year, oas_growth)
    kind = 'couple' if spouse_on_oas else 'single'
    maximum = member if spouse_on_oas else single
    regular = maximum * REGULAR_SHARE[kind]
    top_up = maximum - regular
    if spouse_on_oas is None:
        regular -= income / 2
        top_up -= max(0.0, income - TOP_UP_FLOOR['single']) / 4
    else:
        # Half of the combined income is each spouse's, so each loses half as much.
        left_out = 0.0 if spouse_on_oas else full_oas
        regular -= max(0.0, income - left_out) / 4
        top_up -= max(0.0, income - TOP_UP_FLOOR['couple']) / 8
    return max(0.0, regular) + max(0.0, top_up)
