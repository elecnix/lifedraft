#!/usr/bin/env python3
"""CPP and QPP retirement pension estimated from a person's earnings (issues #365, #621).

A Service Canada or Retraite Québec statement always replaces this estimate on the
contract path.

The pension at 65 has three parts, each a share of the average ceiling of the last five
years. Every month counts at the person's earnings over that year's own ceiling:

- **Base plan, 25%.** The months run from the one after the 18th birthday, or January
  1966 when that is later, to the 65th birthday. A month without earnings counts as zero.
  The lowest months are left out: 15% of them in Quebec, 17% and at most 96 in the CPP.
- **First additional plan, 8.33%**, on earnings up to the first ceiling since 2019.
- **Second additional plan, 33.33%**, on earnings between the two ceilings since 2024.
  Both additional plans add up the best 480 months and divide by 480. Nothing is left out.

Sources:
    Act respecting the Québec Pension Plan, ss. 101, 116.1 to 116.4 and 120:
    https://www.legisquebec.gouv.qc.ca/en/document/cs/R-9
    Retraite Québec's calculation guide for 2026:
    https://www.retraitequebec.gouv.qc.ca/sites/default/files/9373be06/1036-2a-methode-calcul-rente-2026.pdf
    CPP, 32nd actuarial report, A.3.4 and A.5.2:
    https://www.osfi-bsif.gc.ca/en/oca/actuarial-reports/actuarial-report-32nd-canada-pension-plan-revised-version
    CPP drop-out, "a maximum of 8 years":
    https://www.canada.ca/en/employment-social-development/programs/pensions/reports/annual-2024.html
    CPP drop-out, a fraction of a month counts as a month (s. 48(4), amended by Bill C-51):
    https://www.parl.ca/Content/Bills/402/Government/C-51/C-51_4/C-51_4.PDF

Not modelled: from 2042, Quebec multiplies the two additional parts by an adjustment index
(ss. 116.2.1 and 116.2.2).
"""

import math
from dataclasses import dataclass
from datetime import date
from typing import List, Mapping, Optional, Sequence

from countries.canada.retirement import CPP_OAS_BY_YEAR

# ── Constants ────────────────────────────────────────────────────────────────

# The CPP and the QPP began in 1966, so earlier months are not contributory.
_CPP_START_YEAR = 1966

_BASE_RATE = 0.25

# Share of the lowest months left out, and the most months it can leave out.
_DROP_OUT = {"cpp": (0.17, 96), "qpp": (0.15, math.inf)}
# Act respecting the Québec Pension Plan, s. 116.4: never below 120 months. The CPP uses
# the same floor here; no period from 18 to 65 is short enough to reach it.
_MONTHS_ALWAYS_KEPT = 120

_FIRST_ADDITIONAL_RATE = 0.0833
_FIRST_ADDITIONAL_START_YEAR = 2019
# "The additional adjustment percentages that apply from 2019 to 2022" (guide, p. 2).
_FIRST_ADDITIONAL_PHASE_IN = {2019: 0.15, 2020: 0.30, 2021: 0.50, 2022: 0.75}

# CPP2 and QPP2.
_SECOND_ADDITIONAL_RATE = 0.3333
_CPP2_START_YEAR = 2024

_ADDITIONAL_MONTHS = 480

# ── Historical YMPE table (1966–2022) ────────────────────────────────────────
# Fallback for years not covered by CPP_OAS_BY_YEAR (2023+).
# Source: Service Canada / CRA historical YMPE tables.
_HISTORICAL_YMPE: dict = {
    1966: 5000, 1967: 5000, 1968: 5100, 1969: 5200, 1970: 5300,
    1971: 5400, 1972: 5500, 1973: 5600, 1974: 6600, 1975: 7400,
    1976: 8300, 1977: 9300, 1978: 10400, 1979: 11700, 1980: 13100,
    1981: 14700, 1982: 16500, 1983: 18500, 1984: 20800, 1985: 23400,
    1986: 25800, 1987: 25900, 1988: 26500, 1989: 27700, 1990: 28900,
    1991: 30500, 1992: 32200, 1993: 33400, 1994: 34400, 1995: 34900,
    1996: 35400, 1997: 35800, 1998: 36900, 1999: 37400, 2000: 37600,
    2001: 38300, 2002: 39100, 2003: 39900, 2004: 40500, 2005: 41100,
    2006: 42100, 2007: 43700, 2008: 44900, 2009: 46300, 2010: 47200,
    2011: 48300, 2012: 50100, 2013: 51100, 2014: 52500, 2015: 53600,
    2016: 54900, 2017: 55300, 2018: 55900, 2019: 57400, 2020: 58700,
    2021: 61600, 2022: 64900,
}

# ── Dataclasses ──────────────────────────────────────────────────────────────

@dataclass
class EarningsEntry:
    """One year of contributory earnings for CPP estimation.

    DP#1: year is stored, not age.
    DP#3: pure data — no behavior attached.
    """
    year: int
    employment_income: Optional[float] = None


@dataclass(frozen=True)
class CPPBenefitEstimate:
    """Monthly pension at 65, before any adjustment for the age it starts.

    The three parts are rounded to the cent, as the plans publish them.
    """
    base: float
    first_additional: float
    second_additional: float

    @property
    def monthly_at_65(self) -> float:
        return round(self.base + self.first_additional + self.second_additional, 2)


# ── Year-level lookup helpers ────────────────────────────────────────────────

def _contribution_ceilings(year: int):
    """The tax year that contributions are charged on, for a year past the table.

    Pensions and contributions must share one projection (#427). A pension
    ceiling set lower than the contribution ceiling overstates the pension.
    """
    from tax_data import default_tax_provider
    return default_tax_provider().get_year_data(year, "canada", "federal")


def _ympe_for_year(year: int) -> float:
    """Get YMPE for a given year, from 1966, when the CPP began."""
    if year in CPP_OAS_BY_YEAR:
        return CPP_OAS_BY_YEAR[year]["cpp_max_pensionable"]
    if year in _HISTORICAL_YMPE:
        return _HISTORICAL_YMPE[year]
    if year < _CPP_START_YEAR:
        raise ValueError(f"No CPP ceiling for {year}: the plan began in {_CPP_START_YEAR}")
    return _contribution_ceilings(year).cpp_max_pensionable


def _basic_exemption(year: int) -> float:
    """A year of earnings that doesn't exceed this amount counts as zero in the pension.

    Act respecting the Québec Pension Plan, s. 42 for the amount, and ss. 98 and 98.1 for
    the zero. The CPP has the same amount every year (CRA, "Basic exemption amount"), and
    nobody contributes on earnings below it:
    https://www.canada.ca/en/services/benefits/publicpensions/cpp/contributions.html
    """
    if year >= 1998:
        return 3500.0
    percent = 12 if year <= 1974 else 10
    return _ympe_for_year(year) * percent // 10_000 * 100.0


def _yampe_for_year(year: int) -> float:
    """Get YAMPE (CPP2 max pensionable) for a given year."""
    if year < _CPP2_START_YEAR:
        return _ympe_for_year(year)
    if year in CPP_OAS_BY_YEAR and "cpp2_max_pensionable" in CPP_OAS_BY_YEAR[year]:
        return CPP_OAS_BY_YEAR[year]["cpp2_max_pensionable"]
    return _contribution_ceilings(year).cpp2_max_pensionable


# ── Core estimator ───────────────────────────────────────────────────────────

def _months(birth_date: str) -> range:
    """The months of the base period, each as ``year * 12 + month - 1``."""
    born = date.fromisoformat(birth_date)
    birth_month = born.year * 12 + born.month - 1
    return range(max(birth_month + 18 * 12 + 1, _CPP_START_YEAR * 12),
                 birth_month + 65 * 12 + 1)


def compute_benefit_estimate(
    earnings: Sequence[EarningsEntry],
    birth_date: str,
    plan: str,
    price_year: int,
) -> CPPBenefitEstimate:
    """The monthly pension at 65 for these earnings. Pure (DP#3).

    Args:
        earnings: one entry per year. A year that isn't there counts as zero.
        birth_date: ISO ``YYYY-MM-DD``. It decides which months count.
        plan: ``"cpp"`` or ``"qpp"``.
        price_year: the pension is in this year's money.
    """
    income = {e.year: e.employment_income or 0.0 for e in earnings}

    def base_share(year: int) -> float:
        ceiling = _ympe_for_year(year)
        amount = min(income.get(year, 0.0), ceiling)
        return amount / ceiling if amount > _basic_exemption(year) else 0.0

    def second_share(year: int) -> float:
        first = _ympe_for_year(year)
        return max(0.0, min(income.get(year, 0.0), _yampe_for_year(year)) - first) / first

    years = [month // 12 for month in _months(birth_date)]
    drop_rate, most_dropped = _DROP_OUT[plan]
    dropped = min(math.ceil(drop_rate * len(years)), most_dropped,
                  max(0, len(years) - _MONTHS_ALWAYS_KEPT))
    kept = sorted(base_share(y) for y in years)[dropped:]

    def additional(shares: List[float]) -> float:
        return sum(sorted(shares, reverse=True)[:_ADDITIONAL_MONTHS]) / _ADDITIONAL_MONTHS

    first = additional([base_share(y) * _FIRST_ADDITIONAL_PHASE_IN.get(y, 1.0)
                        for y in years if y >= _FIRST_ADDITIONAL_START_YEAR])
    second = additional([second_share(y) for y in years if y >= _CPP2_START_YEAR])

    average_ceiling = sum(_ympe_for_year(y) for y in range(price_year - 4, price_year + 1)) / 5 / 12
    return CPPBenefitEstimate(
        base=round(_BASE_RATE * average_ceiling * sum(kept) / len(kept), 2),
        first_additional=round(_FIRST_ADDITIONAL_RATE * average_ceiling * first, 2),
        second_additional=round(_SECOND_ADDITIONAL_RATE * average_ceiling * second, 2),
    )


def years_without_declared_earnings(earnings: Sequence[EarningsEntry], birth_date: str,
                                    before_year: int) -> List[List[int]]:
    """The past years of the base period that no entry covers, as ``[first, last]`` spans.

    The estimate counts them as zero. That is too low for someone who worked in them.
    """
    declared = {e.year for e in earnings}
    spans: List[List[int]] = []
    for year in sorted({month // 12 for month in _months(birth_date)}):
        if year >= before_year or year in declared:
            continue
        if spans and spans[-1][1] == year - 1:
            spans[-1][1] = year
        else:
            spans.append([year, year])
    return spans


# ── Earnings series construction (issue #390) ────────────────────────────────

PENSIONABLE_KINDS = frozenset({"employment", "self_employment"})


def build_earnings_for_estimate(
    *,
    earnings_history: Optional[Sequence[Mapping]] = None,
    incomes: Optional[Sequence[Mapping]] = None,
    salary_growth: float = 0.0,
    as_of_year: int,
    birth_year: int,
    end_age: int = 65,
    as_of_date: Optional[str] = None,
) -> List[EarningsEntry]:
    """The person's pensionable earnings by calendar year, from their document.

    Pure (DP#3). A year counts what the document declares, and nothing else (#621):

    1. ``earnings_history`` wins for every year it names. ``null`` is a year known to
       have no earnings, so it counts as zero.
    2. In every other year, each job (employment or self-employment) counts from its
       start to its end, by day. Jobs held at the same time add up.
    3. After the ``as_of`` year, a job counts until the person reaches ``end_age``. As in
       the projection, a job running on ``as_of`` grows with ``salary_growth``, and an
       employment that starts later keeps its declared amount and replaces the
       employment running before it (issue #653).

    Someone without a job is not credited with one: no year is added after the last
    declared earnings.

    ``as_of_date`` (ISO ``YYYY-MM-DD``) defaults to Dec 31 of ``as_of_year``.
    ``self_employment`` uses gross ``amount`` (T2125 netting out of scope).
    """
    as_of = date.fromisoformat(as_of_date or f"{as_of_year}-12-31")
    last_year = max(as_of_year, birth_year + end_age - 1)
    jobs = [
        (inc["kind"] == "employment", float(inc["amount"]), date.fromisoformat(inc["from"]),
         date.fromisoformat(inc["to"]) if inc["to"] else date(last_year + 1, 1, 1))
        for inc in incomes or () if inc["kind"] in PENSIONABLE_KINDS
    ]
    later_jobs = [(start, end) for employed, _, start, end in jobs if employed and start > as_of]

    by_year: dict[int, float] = {}
    for employed, amount, start, end in jobs:
        for year in range(start.year, min(end.year, last_year) + 1):
            new_year = date(year, 1, 1), date(year + 1, 1, 1)
            window = max(start, new_year[0]), min(end, new_year[1])
            days = _days_shared(window, new_year)
            if start <= as_of:
                if employed:
                    days -= sum(_days_shared(window, later) for later in later_jobs)
                paid = amount * (1.0 + salary_growth) ** max(0, year - as_of_year)
            else:
                paid = amount
            if days > 0:
                share = days / (new_year[1] - new_year[0]).days
                by_year[year] = by_year.get(year, 0.0) + paid * share

    for entry in earnings_history or ():
        declared = entry["employment_income"]
        by_year[entry["year"]] = 0.0 if declared is None else float(declared)

    return [EarningsEntry(year=y, employment_income=by_year[y]) for y in sorted(by_year)]


def _days_shared(a: tuple, b: tuple) -> int:
    """The days two ``[from, to)`` windows have in common."""
    return max(0, (min(a[1], b[1]) - max(a[0], b[0])).days)
