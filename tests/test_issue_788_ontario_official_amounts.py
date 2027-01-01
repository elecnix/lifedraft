"""Ontario's yearly figures match the published forms (issue #788).

Each expected value was read in the document named beside it, never in the code.
"""

import pytest

from countries.canada.income_type import _provincial_dtc_fallback
from countries.canada.provinces.ontario.ontario_credits import ontario_health_premium
from countries.canada.tax_calc import compute_total_tax
from model_fidelity import FidelityContext, active_approximations
from tax_data import TaxDataProvider

_CRA = "https://www.canada.ca/content/dam/cra-arc/formspubs"
ON428_2025 = f"{_CRA}/pbg/5006-c/5006-c-25e.pdf"
ON428_WORKSHEET_2025 = f"{_CRA}/pbg/5006-d/5006-d-25e.pdf"
T4127_2026 = f"{_CRA}/pub/t4127-jan/t4127-01-26e.pdf"

# year -> (upper limit of each bracket, basic personal amount, source)
PUBLISHED = {
    2025: ([52_886, 105_775, 150_000, 220_000], 12_747, ON428_2025),
    2026: ([53_891, 107_785, 150_000, 220_000], 12_989, T4127_2026),
}


def _ontario(year):
    return TaxDataProvider().get_year_data(year, 'canada', 'ontario')


@pytest.mark.parametrize('year', sorted(PUBLISHED))
def test_the_brackets_are_the_published_ones(year):
    limits, _, source = PUBLISHED[year]
    brackets = _ontario(year).provincial_brackets
    assert [b.max_income for b in brackets] == limits + [0], source
    assert [b.min_income for b in brackets] == [0] + limits, source


@pytest.mark.parametrize('year', sorted(PUBLISHED))
def test_the_basic_personal_amount_is_the_published_one(year):
    _, amount, source = PUBLISHED[year]
    assert _ontario(year).basic_personal_amount == amount, source


# Part A of form ON428: tax at the bottom of the bracket, plus its rate on the
# rest. For 60,000 in 2025: 52,886 x 5.05% + 7,114 x 9.15% = 3,321.67.
@pytest.mark.parametrize('year, income, tax', [
    (2025, 60_000, 3_321.67),
    (2025, 120_000, 9_097.60),
    (2025, 200_000, 18_525.60),
    (2026, 60_000, 3_280.47),
    (2026, 120_000, 9_015.99),
    (2026, 200_000, 18_443.99),
])
def test_ontario_tax_on_income_matches_the_form(year, income, tax):
    result = compute_total_tax(income, year=year, province='ontario')
    assert result['breakdown']['provincial_tax'] == pytest.approx(tax, abs=0.01)


# Line 61520: 10% of eligible dividends and 2.9863% of the others, both on the
# taxable amount. The 2026 worksheet isn't published yet, so 2026 repeats 2025.
@pytest.mark.parametrize('year', sorted(PUBLISHED))
def test_the_dividend_tax_credit_rates_are_the_published_ones(year):
    data = _ontario(year)
    assert data.provincial_eligible_dtc_rate == 0.10, ON428_WORKSHEET_2025
    assert data.provincial_non_eligible_dtc_rate == 0.029863, ON428_WORKSHEET_2025


def test_the_dividend_rates_used_without_year_data_are_the_same():
    assert _provincial_dtc_fallback('ontario') == {
        'eligible_dtc_rate': 0.10, 'non_eligible_dtc_rate': 0.029863}


# Line 89 of form ON428 for 2025. The amounts are the same in both years held.
@pytest.mark.parametrize('income, premium', [
    (20_000, 0), (25_000, 300), (36_000, 300), (38_500, 450), (48_000, 450),
    (48_600, 600), (72_000, 600), (72_600, 750), (200_000, 750),
    (200_300, 825), (200_600, 900), (250_000, 900),
])
def test_the_health_premium_matches_the_chart(income, premium):
    for year in PUBLISHED:
        assert ontario_health_premium(income, year=year) == pytest.approx(premium), ON428_2025


# After the last published year, amounts are projected. Ontario indexes the
# first two bracket limits, but the 150,000 and 220,000 ones are fixed: both
# documents above give the same figures for 2025 and 2026.
def test_the_two_fixed_bracket_limits_stay_put_in_later_years():
    provider = TaxDataProvider()
    provider.indexation_rate = 0.02
    brackets = provider.get_year_data(2036, 'canada', 'ontario').provincial_brackets
    growth = 1.02 ** 10
    assert [b.max_income for b in brackets] == pytest.approx(
        [53_891 * growth, 107_785 * growth, 150_000, 220_000, 0], abs=0.01)
    assert [b.min_income for b in brackets] == pytest.approx(
        [0, 53_891 * growth, 107_785 * growth, 150_000, 220_000], abs=0.01)


def test_the_surtax_the_premium_and_the_credits_dont_vanish_in_later_years():
    provider = TaxDataProvider()
    provider.indexation_rate = 0.02
    base = provider.get_year_data(2026, 'canada', 'ontario')
    later = provider.get_year_data(2027, 'canada', 'ontario')
    for name in ('on_surtax_threshold_1', 'on_surtax_threshold_2',
                 'on_ostc_amount_per_person', 'on_ostc_single_threshold',
                 'on_ostc_family_threshold'):
        assert getattr(later, name) == pytest.approx(
            getattr(base, name) * 1.02, abs=0.01), name
    for name in ('on_surtax_rate_1', 'on_surtax_rate_2', 'on_health_premium_tiers',
                 'on_ostc_reduction_rate', 'on_lift_max', 'on_lift_rate',
                 'on_lift_individual_threshold', 'on_lift_family_threshold',
                 'on_lift_reduction_rate'):
        assert getattr(later, name) == getattr(base, name), name


# At 2% a year, 107,785 passes the fixed 150,000 in 2043. From then on, the
# 11.16% bracket is empty: 9.15% runs up to 150,000 and 12.16% starts there.
def test_an_indexed_limit_never_passes_a_fixed_one():
    provider = TaxDataProvider()
    provider.indexation_rate = 0.02
    first = 53_891 * 1.02 ** 20
    brackets = provider.get_year_data(2046, 'canada', 'ontario').provincial_brackets
    assert [(b.min_income, b.max_income, b.rate) for b in brackets] == [
        (0, pytest.approx(first, abs=0.01), 0.0505),
        (pytest.approx(first, abs=0.01), 150_000, 0.0915),
        (150_000, 220_000, 0.1216),
        (220_000, 0, 0.1316),
    ]
    tax = compute_total_tax(200_000, year=2046, province='ontario',
                            provider=provider)['breakdown']['provincial_tax']
    assert tax == pytest.approx(
        first * 0.0505 + (150_000 - first) * 0.0915 + 50_000 * 0.1216, abs=0.01)


# No published rule says what happens once the indexed limit reaches 150,000, so
# a run that gets there says that it assumes one.
def _run_config(province='ontario', years=30, inflation=0.02, frozen=False):
    return {
        'family': {'members': [{'role': 'primary', 'birth_year': 1980,
                                'gross_income': 100_000}], 'children': []},
        'assumptions': {'start_year': 2026, 'projection_years': years,
                        'inflation': inflation, 'frozen_brackets': frozen},
        'tax': {'province': province},
    }


@pytest.mark.parametrize('config, said', [
    (_run_config(years=18), True),            # 2026 to 2043
    (_run_config(years=17), False),           # ends in 2042
    (_run_config(years=12, inflation=0.04), True),
    (_run_config(frozen=True), False),        # every year uses the first year's limits
    (_run_config(province='quebec'), False),
])
def test_the_report_states_the_assumption_when_a_run_reaches_that_year(config, said):
    active = {a.id for a in active_approximations(config)}
    assert ('ontario_bracket_limit_stops' in active) == said


def test_the_finding_names_the_first_year():
    (approximation,) = [a for a in active_approximations(_run_config())
                        if a.id == 'ontario_bracket_limit_stops']
    (finding,) = approximation.findings(FidelityContext(cfg=_run_config()))
    assert '2043' in finding
