"""Issue #327: the Guaranteed Income Supplement pays what the government publishes.

Every cut-off below comes from the government's quarterly reports, Table 5: the income
at which the supplement ends, and the one at which its top-up ends.
https://www.canada.ca/en/employment-social-development/programs/pensions/pension/statistics/2026-quarterly-october-december.html
and the same address for each quarter from January 2023.
"""

import math

import pytest

from countries.canada.gis import GIS_MAXIMUMS, REGULAR_SHARE, gis_benefit, work_income_that_counts

# Quarter: full OAS pension; one person: maximum, end, end of the top-up; spouse of
# someone without the OAS: end, end of the top-up; spouse of a pensioner: the same three.
QUARTERS = {
    (2023, 1): (687.56, 1026.96, 20832, 9680, 49920, 19360, 618.15, 27552, 8416),
    (2023, 2): (691.00, 1032.10, 20952, 9680, 50208, 19360, 621.25, 27648, 8416),
    (2023, 3): (698.60, 1043.45, 21168, 9776, 50736, 19552, 628.09, 27984, 8416),
    (2023, 4): (707.68, 1057.01, 21456, 9872, 51408, 19744, 636.26, 28320, 8512),
    (2024, 1): (713.34, 1065.47, 21624, 9968, 51840, 19936, 641.35, 28560, 8512),
    (2024, 2): (713.34, 1065.47, 21624, 9968, 51840, 19936, 641.35, 28560, 8512),
    (2024, 3): (718.33, 1072.93, 21768, 10016, 52176, 20032, 645.84, 28752, 8608),
    (2024, 4): (727.67, 1086.88, 22056, 10112, 52848, 20224, 654.23, 29136, 8608),
    (2025, 1): (727.67, 1086.88, 22056, 10112, 52848, 20224, 654.23, 29136, 8608),
    (2025, 2): (727.67, 1086.88, 22056, 10112, 52848, 20224, 654.23, 29136, 8608),
    (2025, 3): (734.95, 1097.75, 22272, 10208, 53376, 20416, 660.78, 29424, 8704),
    (2025, 4): (740.09, 1105.43, 22440, 10256, 53808, 20512, 665.41, 29616, 8704),
    (2026, 1): (742.31, 1108.74, 22488, 10256, 53904, 20512, 667.41, 29712, 8704),
    (2026, 2): (743.05, 1109.85, 22512, 10256, 53952, 20512, 668.08, 29760, 8704),
    (2026, 3): (751.97, 1123.17, 22800, 10352, 54624, 20704, 676.09, 30096, 8800),
    (2026, 4): (762.50, 1138.90, 23112, 10496, 55392, 20992, 685.56, 30528, 8800),
}


@pytest.mark.parametrize('year', [2023, 2024, 2025, 2026])
def test_a_year_is_three_times_its_four_published_months(year):
    quarters = [QUARTERS[year, quarter] for quarter in (1, 2, 3, 4)]
    assert GIS_MAXIMUMS[year] == pytest.approx(
        (3 * sum(q[1] for q in quarters), 3 * sum(q[6] for q in quarters)))
    assert gis_benefit(0, year=year) == pytest.approx(GIS_MAXIMUMS[year][0])
    assert gis_benefit(0, year=year, spouse_on_oas=True) == pytest.approx(GIS_MAXIMUMS[year][1])


@pytest.mark.parametrize('quarter', QUARTERS.values(), ids=lambda q: f'{q[1]}')
def test_the_rates_reach_zero_at_every_published_cut_off(quarter):
    """The tables move in steps of 24 of income for one person and 48 for a couple, or
    twice that for the top-up, so each part ends within one step of its cut-off."""
    oas, single, end, top_end, alone_end, alone_top_end, member, pair_end, pair_top_end = quarter
    regular, top_up = single * REGULAR_SHARE['single'], single * (1 - REGULAR_SHARE['single'])
    assert end - 24 <= 12 * regular / 0.50 <= end
    assert top_end - 48 <= 2_000 + 12 * top_up / 0.25 <= top_end
    # A full pension is left out here, rounded up to a multiple of 4 a month.
    assert alone_end == 2 * end + 12 * 4 * math.ceil(oas / 4)
    assert alone_top_end - 96 <= 4_000 + 12 * top_up / 0.125 <= alone_top_end
    regular, top_up = member * REGULAR_SHARE['couple'], member * (1 - REGULAR_SHARE['couple'])
    assert pair_end - 48 <= 12 * regular / 0.25 <= pair_end
    assert pair_top_end - 96 <= 4_000 + 12 * top_up / 0.125 <= pair_top_end


def test_ten_thousand_of_pension_leaves_half_of_the_supplement():
    """13,441.98 less half of 10,000, less a quarter of the 8,000 above 2,000."""
    assert gis_benefit(10_000, year=2026) == pytest.approx(13_441.98 - 5_000 - 2_000)


def test_each_member_of_a_couple_loses_a_quarter_of_the_combined_income():
    """8,091.42 less a quarter of 6,000, less an eighth of the 2,000 above 4,000."""
    assert gis_benefit(6_000, year=2026, spouse_on_oas=True) == pytest.approx(
        8_091.42 - 1_500 - 250)


def test_the_spouse_of_someone_without_the_oas_gets_the_single_amount():
    """One full pension of 9,000 is left out of the combined 20,000 for the regular part.
    The top-up loses an eighth of the 16,000 above 4,000."""
    assert gis_benefit(20_000, year=2026, spouse_on_oas=False, full_oas=9_000) == (
        pytest.approx(13_441.98 - 11_000 / 4 - 16_000 / 8))


def test_the_supplement_never_goes_below_zero():
    assert gis_benefit(60_000, year=2026) == 0
    assert gis_benefit(60_000, year=2026, spouse_on_oas=True) == 0


@pytest.mark.parametrize('pay, counted', [(0, 0), (5_000, 0), (9_000, 2_000), (15_000, 5_000),
                                          (60_000, 50_000)])
def test_only_part_of_a_pay_counts(pay, counted):
    """The first 5,000 is exempt, and half of the next 10,000."""
    assert work_income_that_counts(pay) == counted


def test_a_year_after_the_tables_follows_the_oas():
    assert gis_benefit(0, year=2036, oas_growth=1.2) == pytest.approx(13_441.98 * 1.2)
    assert gis_benefit(0, year=2036) == pytest.approx(13_441.98)


@pytest.mark.parametrize("declared", [None, 8_000])
def test_the_oas_and_the_gis_of_a_household_grow_together(declared):
    """The OAS doesn't grow after 2026 (#649), unless the household declares its amount."""
    from simulation import FamilySimulation, SimulationConfig
    oas = {} if declared is None else {"oas_annual_max": declared}
    results = FamilySimulation(SimulationConfig(
        projection_years=8, start_year=2024, investment_return=0.0, non_reg_yield_rate=0.0,
        inflation=0.02, savings_rate=0.0, house_value=0, mortgage_balance=0, margin_available=0,
        children=[], family_members=[{"role": "primary", "gross_income": 0, "birth_year": 1955,
                                      "retirement_age": 65}],
        retirement_data={"spending_target": 0.0, **oas}), use_readvanceable=False).run()
    in_2026, in_2031 = results[2], results[7]
    growth = in_2031.oas_income / in_2026.oas_income
    assert growth == pytest.approx(1.0 if declared is None else 1.02 ** 5)
    assert in_2026.gis_income == pytest.approx(13_441.98)
    assert in_2031.gis_income == pytest.approx(13_441.98 * growth)


def test_a_year_before_the_tables_is_refused():
    with pytest.raises(ValueError, match='2022'):
        gis_benefit(0, year=2022)
