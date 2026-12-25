"""Issue #327: only an adult who receives the Old Age Security pension (OAS) gets the GIS.

"You are 65 or older", "You live in Canada", "You get the Old Age Security (OAS) pension":
https://www.canada.ca/en/services/benefits/publicpensions/old-age-security/guaranteed-income-supplement/eligibility.html
"""
import pytest

from countries.canada.gis import gis_benefit
from countries.canada.retirement import get_oas_annual_max
from simulation import FamilySimulation, SimulationConfig


def _adult(role, birth_year, **fields):
    return {"role": role, "gross_income": 0, "birth_year": birth_year, "retirement_age": 60,
            "cpp_monthly_estimated": 0, "pension_income_annual": 0, **fields}


def _run(*adults, **retirement):
    cfg = SimulationConfig(
        projection_years=2, start_year=2025, investment_return=0.0, non_reg_yield_rate=0.0,
        inflation=0.0, salary_growth=0.0, savings_rate=0.0, house_value=0, mortgage_balance=0,
        margin_available=0, children=[], family_members=list(adults),
        retirement_data={"spending_target": 0.0, **retirement})
    return FamilySimulation(cfg, use_readvanceable=False).run()[1]


def test_a_single_person_on_oas_receives_it():
    assert _run(_adult("primary", 1956)).gis_income == pytest.approx(gis_benefit(0, year=2026))


def test_nobody_receives_it_before_65():
    year = _run(_adult("primary", 1962))
    assert year.oas_income == 0
    assert year.gis_income == 0


def test_someone_who_postpones_the_oas_waits_for_the_gis_too():
    year = _run(_adult("primary", 1959, oas_start_age=70))
    assert year.oas_income == 0
    assert year.gis_income == 0


def test_someone_without_any_oas_has_no_gis():
    year = _run(_adult("primary", 1956), oas_annual_max=0)
    assert year.oas_income == 0
    assert year.gis_income == 0


def test_a_couple_on_oas_receives_it_twice():
    year = _run(_adult("primary", 1956, pension_income_annual=6_000), _adult("spouse", 1957))
    each = gis_benefit(6_000, year=2026, spouse_on_oas=True)
    assert year.gis_income == pytest.approx(2 * each)


@pytest.mark.parametrize("ages", [(1956, 1964), (1964, 1956)])
def test_one_of_a_couple_on_oas_receives_the_single_maximum(ages):
    """A full OAS pension is left out of the couple's income first."""
    year = _run(_adult("primary", ages[0], pension_income_annual=20_000), _adult("spouse", ages[1]))
    expected = gis_benefit(20_000, year=2026, spouse_on_oas=False,
                           full_oas=get_oas_annual_max(2026))
    assert year.gis_income == pytest.approx(expected)
    assert expected > 5_000


def test_a_spouse_who_still_works_receives_neither():
    """10,000 of the 20,000 they earn lowers the supplement of the one who retired."""
    year = _run(_adult("primary", 1956),
                _adult("spouse", 1956, gross_income=20_000, retirement_age=75))
    expected = gis_benefit(10_000, year=2026, spouse_on_oas=False,
                           full_oas=get_oas_annual_max(2026))
    assert year.gis_income == pytest.approx(expected)
