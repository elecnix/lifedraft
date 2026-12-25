#!/usr/bin/env python3
"""
CPP Retirement Benefit Estimator — issue #365.

Computes CPP retirement benefit estimates from a contributory earnings
history (YMPE-capped earnings per year), applying dropout provisions
and age-adjustment factors for start ages 60/65/70. Handles CPP2
(second additional) tier where applicable.

Design:
- DP#3: Pure functions — same inputs → same outputs.
- DP#10: One module per program — CPP estimator lives here.
- DP#20: Uses year-versioned getters from retirement.py for 2023+.
- DP#25: Imports from retirement.py and tax_data (data layer) — never
  imports from simulation or optimization layers.
- DP#15: No personal data in defaults. All example data uses round numbers.

Callers that supply a contributory earnings series (explicit
earnings_history and/or incomes projected with salary_growth — issue #390)
get a grounded estimate; a Service Canada / Retraite Québec Statement
always replaces it on the contract path.

Algorithm:
    - Compute ratios over a contributory-period span (data span or 40 years).
    - Missing years *inside* the span count as zero (sparse careers get lower
      benefit). Issue #390: when the span must grow to the 40-year minimum,
      pad BEFORE the first data year — never zero-pad after the last known /
      projected year (callers extend through age 65 with projected income).
    - General dropout (17%, max 8 years) removes lowest ratio-years.
    - Average ratio × max_benefit_65 → base benefit at 65.
    - CPP2 tier computed in parallel for 2024+ earnings above YMPE.
    - Age factors: 0.6%/month penalty before 65, 0.7%/month bonus after 65.

Quebec (issue #390): ``plan="qpp"`` swaps the age-65 *max benefit* table for
Retraite Québec year-versioned maxima. YMPE / YAMPE history and the CPP2
tier remain CPP-table-centric (shared ceilings; boiling-ocean avoided).

References:
    https://www.canada.ca/en/services/benefits/publicpensions/cpp/cpp-benefit.html
    https://www.canada.ca/en/services/benefits/publicpensions/cpp/cpp-benefit/amount.html
    CPP2: https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/calculating-deductions/making-deductions/second-additional-cpp-contribution-rates-maximums.html
"""

from dataclasses import dataclass
from datetime import date
from typing import List, Mapping, Optional, Sequence

from countries.canada.retirement import (
    CPP_EARLY_START_PENALTY,
    CPP_LATE_START_BONUS,
    CPP_OAS_BY_YEAR,
)

# ── Constants ────────────────────────────────────────────────────────────────

# General dropout: exclude the lowest 17% of contributory years.
# Floor at 1 year for careers > 5 years, capped at 8 (pre-2012 rule).
_GENERAL_DROPOUT_RATIO = 0.17
_MAX_DROPOUT_YEARS = 8

# Minimum contributory period span (for sparse careers).
# Without this, a single-year entry would appear as a full career at YMPE.
_MIN_CONTRIBUTORY_SPAN = 40

# The CPP began in 1966, so earlier years are not contributory years.
_CPP_START_YEAR = 1966

# CPP2 (second additional) introduced in 2024.
_CPP2_START_YEAR = 2024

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

# ── QPP max retirement benefit at 65 (issue #390) ────────────────────────────
# Year-versioned Retraite Québec maxima. Used only when plan="qpp".
# Source: countries/canada/provinces/quebec/tax_data.py (DP#20 / DP#52).
# YMPE/YAMPE/CPP2 remain on the CPP tables above (shared ceilings).
_QPP_MAX_BENEFIT_65: dict = {
    2023: 15170,
    2024: 17334,
    2025: 17334,
    2026: 17334,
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


@dataclass
class CPPBenefitEstimate:
    """CPP benefit estimates at ages 60, 65, and 70.

    Values are monthly benefit estimates in the reference year's dollars.
    Zero when earnings history is insufficient or start_age is invalid.
    """
    age_60_monthly: float = 0.0
    age_65_monthly: float = 0.0
    age_70_monthly: float = 0.0
    cpp2_age_60_monthly: float = 0.0
    cpp2_age_65_monthly: float = 0.0
    cpp2_age_70_monthly: float = 0.0
    contributory_period_years: int = 0
    dropout_years: int = 0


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


def _yampe_for_year(year: int) -> float:
    """Get YAMPE (CPP2 max pensionable) for a given year."""
    if year < _CPP2_START_YEAR:
        return _ympe_for_year(year)
    if year in CPP_OAS_BY_YEAR and "cpp2_max_pensionable" in CPP_OAS_BY_YEAR[year]:
        return CPP_OAS_BY_YEAR[year]["cpp2_max_pensionable"]
    return _contribution_ceilings(year).cpp2_max_pensionable


def _max_benefit_for_year(year: int, plan: str = "cpp") -> float:
    """Get max CPP/QPP retirement benefit at 65, with fallback.

    ``plan="qpp"`` (issue #390) uses Retraite Québec maxima when known;
    falls back to the latest QPP row, then to CPP if the QPP table is empty.
    """
    if plan == "qpp":
        if year in _QPP_MAX_BENEFIT_65:
            return _QPP_MAX_BENEFIT_65[year]
        if _QPP_MAX_BENEFIT_65:
            max_known = max(_QPP_MAX_BENEFIT_65.keys())
            if year > max_known:
                return _QPP_MAX_BENEFIT_65[max_known]
            # Before the QPP table: fall through to CPP historical maxima
            # rather than inventing a 2023 QPP value for 1990 (Cite #390).
    if year in CPP_OAS_BY_YEAR:
        return CPP_OAS_BY_YEAR[year]["cpp_max_benefit_65"]
    max_known = max(CPP_OAS_BY_YEAR.keys())
    return CPP_OAS_BY_YEAR[max_known]["cpp_max_benefit_65"]


def _cpp2_max_benefit(year: int) -> float:
    """Get max CPP2 annual benefit at 65, with fallback."""
    if year < _CPP2_START_YEAR:
        return 0.0
    if year in CPP_OAS_BY_YEAR and "cpp2_max_benefit" in CPP_OAS_BY_YEAR[year]:
        return CPP_OAS_BY_YEAR[year]["cpp2_max_benefit"]
    # Future year: use latest known
    max_known = max(CPP_OAS_BY_YEAR.keys())
    return CPP_OAS_BY_YEAR[max_known].get("cpp2_max_benefit", 0.0)


# ── Age adjustment ───────────────────────────────────────────────────────────

def _age_factor(start_age: int) -> float:
    """Age adjustment factor for CPP take-up.

    - Before 65: 0.6% penalty per month (max 36% at 60).
    - After 65: 0.7% bonus per month (max 42% at 70).
    """
    if start_age < 65:
        months_early = (65 - start_age) * 12
        return max(0.0, 1.0 - months_early * CPP_EARLY_START_PENALTY)
    elif start_age > 65:
        months_late = (start_age - 65) * 12
        return 1.0 + months_late * CPP_LATE_START_BONUS
    return 1.0


# ── Core estimator ───────────────────────────────────────────────────────────

def compute_benefit_estimate(
    earnings: Sequence[EarningsEntry],
    start_age: int = 65,
    plan: str = "cpp",
) -> CPPBenefitEstimate:
    """Compute CPP/QPP retirement benefit estimates from earnings history.

    Pure function (DP#3): same (earnings, start_age, plan) → same result.

    Algorithm:
    1. Filter valid years, from 1966. Map year → (base_ratio, cpp2_ratio).
    2. Determine contributory span: from first_data_year to last_data_year.
       If shorter than _MIN_CONTRIBUTORY_SPAN, pad BEFORE first_data_year
       (issue #390 — never zero-pad after the last known/projected year).
    3. Fill missing years *inside* the span with zero ratios.
    4. Apply general dropout (17%, max 8) to the full-span ratio series.
    5. Average retained ratios.
    6. Multiply average by max_benefit_65 (year-versioned, DP#20; QPP table
       when plan="qpp").
    7. Apply age-adjustment factors for 60, 65, 70.

    CPP2 tier computed in parallel on YMPE→YAMPE band earnings (CPP tables
    even when plan="qpp" — shared ceilings; see module docstring).

    Args:
        earnings: List of EarningsEntry per contributory year.
        start_age: Age at which to start CPP/QPP (60-70).
        plan: ``"cpp"`` (default) or ``"qpp"`` for the age-65 max benefit table.

    Returns:
        CPPBenefitEstimate with monthly benefit values.
    """
    if not 60 <= start_age <= 70:
        return CPPBenefitEstimate()

    # Filter to valid entries: from 1966, income not None
    year_data: dict[int, tuple[float, float]] = {}  # year → (base, cpp2)
    all_entry_years = set()
    for entry in earnings:
        if entry.year < _CPP_START_YEAR:
            continue
        all_entry_years.add(entry.year)
        if entry.employment_income is None:
            continue
        ympe = _ympe_for_year(entry.year)

        income = entry.employment_income
        base_ratio = min(max(income, 0.0), ympe) / ympe

        yampe = _yampe_for_year(entry.year)
        cpp2_range = yampe - ympe
        if cpp2_range > 0:
            above_ympe = max(0.0, min(income - ympe, cpp2_range))
            cpp2_ratio = above_ympe / cpp2_range
        else:
            cpp2_ratio = 0.0

        year_data[entry.year] = (base_ratio, cpp2_ratio)

    if not all_entry_years:
        return CPPBenefitEstimate()

    # ── Determine contributory span ────────────────────────────────────
    # Issue #390: pad BEFORE first_year when the data span is short — never
    # invent zero contributory years after the last known / projected year
    # (callers extend through age 65 with incomes + salary_growth). For a
    # series that is still short of 40 years after that extension, the same
    # count of zero-ratio years is used either way; placing them before the
    # career keeps "after last year" free of fabricated zeros.
    first_year = min(all_entry_years)
    last_year = max(all_entry_years)
    data_span = last_year - first_year + 1
    if data_span >= _MIN_CONTRIBUTORY_SPAN:
        span_start = first_year
        span_end = last_year
    else:
        span_end = last_year
        span_start = span_end - _MIN_CONTRIBUTORY_SPAN + 1
    contrib_span = span_end - span_start + 1

    # Fill ratios over the full span (missing years inside → 0.0)
    base_ratios = [
        year_data.get(y, (0.0, 0.0))[0]
        for y in range(span_start, span_end + 1)
    ]
    cpp2_ratios = [
        year_data.get(y, (0.0, 0.0))[1]
        for y in range(span_start, span_end + 1)
    ]

    # ── Dropout ────────────────────────────────────────────────────────
    base_avg, dropout_count = _dropout_average(base_ratios)
    cpp2_avg, _ = _dropout_average(cpp2_ratios)

    # ── Max benefit reference ──────────────────────────────────────────
    max_benefit_65 = _max_benefit_for_year(last_year, plan=plan)
    cpp2_max = _cpp2_max_benefit(last_year)

    # ── Compute benefits ───────────────────────────────────────────────
    base_65_annual = base_avg * max_benefit_65
    cpp2_65_annual = cpp2_avg * cpp2_max

    return CPPBenefitEstimate(
        age_60_monthly=round(base_65_annual * _age_factor(60) / 12, 2),
        age_65_monthly=round(base_65_annual / 12, 2),
        age_70_monthly=round(base_65_annual * _age_factor(70) / 12, 2),
        cpp2_age_60_monthly=round(cpp2_65_annual * _age_factor(60) / 12, 2),
        cpp2_age_65_monthly=round(cpp2_65_annual / 12, 2),
        cpp2_age_70_monthly=round(cpp2_65_annual * _age_factor(70) / 12, 2),
        contributory_period_years=contrib_span,
        dropout_years=dropout_count,
    )


def _dropout_average(ratios: list) -> tuple:
    """Apply general dropout and compute average ratio.

    Returns (avg_ratio, dropout_count).
    """
    total = len(ratios)
    if total == 0:
        return 0.0, 0

    n_drop = int(total * _GENERAL_DROPOUT_RATIO)
    if n_drop == 0 and total >= 5:
        n_drop = 1
    n_drop = min(n_drop, _MAX_DROPOUT_YEARS)

    sorted_ratios = sorted(ratios)
    retained = sorted_ratios[n_drop:] if n_drop < total else []

    if not retained:
        return 0.0, n_drop

    return sum(retained) / len(retained), n_drop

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
