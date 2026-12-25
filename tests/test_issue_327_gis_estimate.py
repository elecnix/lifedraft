"""Issue #327: the year someone stops working, the GIS can use an estimate of this year.

"We will recalculate your benefit and base your payments on either your actual income or your
estimated income, whichever is to your advantage." The estimate holds this year's pay, pensions
and RRIF payments, in form ISP-3041:
https://catalogue.servicecanada.gc.ca/apps/EForms/pdf/en/ISP-3041.pdf
"""
import pytest

from countries.canada.gis import gis_benefit
from countries.canada.retirement import get_oas_annual_max
from simulation import FamilySimulation, SimulationConfig


def _adult(role="primary", birth_year=1956, **fields):
    return {"role": role, "gross_income": 0, "birth_year": birth_year, "retirement_age": 60,
            "cpp_monthly_estimated": 0, "pension_income_annual": 0, **fields}


def _just_retired(pay, role="primary", **fields):
    """Works in 2024 and stops in 2025, at 69."""
    return _adult(role, gross_income=pay, retirement_age=69, **fields)


def _run(*adults, savings=0.0, interest=0.0, spending=0.0, **fields):
    cfg = SimulationConfig(**{**dict(
        projection_years=3, start_year=2024, investment_return=interest, non_reg_yield_rate=0.0,
        inflation=0.0, salary_growth=0.0, savings_rate=0.0, house_value=0, mortgage_balance=0,
        margin_available=0, children=[], family_members=list(adults),
        portfolio_data={"accounts": {"non_reg": {
            "balance": savings, "cost_basis": savings, "yield": {"interest": interest}}}},
        retirement_data={"spending_target": spending}), **fields})
    return FamilySimulation(cfg, use_readvanceable=False).run()


def test_this_years_pension_replaces_last_years_pay():
    results = _run(_just_retired(60_000, pension_income_annual=3_000, cpp_monthly_estimated=100))
    pension = results[1].cpp_income + results[1].pension_income
    assert pension > 3_500
    assert results[1].gis_income == pytest.approx(gis_benefit(pension, year=2025))


def test_what_savings_paid_last_year_stays():
    results = _run(_just_retired(60_000, pension_income_annual=3_000),
                   savings=50_000, interest=0.02)
    assert results[1].gis_income == pytest.approx(gis_benefit(3_000 + 1_000, year=2025))


def test_last_years_income_is_kept_when_it_is_lower():
    """A pay of 5,000 doesn't count, and the pension that replaces it would."""
    results = _run(_just_retired(5_000, pension_income_annual=3_000))
    assert results[1].gis_income == pytest.approx(gis_benefit(0, year=2025))


def test_the_year_after_uses_the_first_year_of_retirement():
    results = _run(_just_retired(60_000, rrsp_balance=100_000), spending=30_000)
    drawn = results[1].drawdown_taxable
    assert drawn > 10_000
    assert results[1].gis_income == pytest.approx(gis_benefit(0, year=2025))
    assert results[2].gis_income == pytest.approx(gis_benefit(drawn, year=2026))


def test_the_rrif_minimum_is_replaced_and_not_counted_twice():
    """5.28 % is due at 71 and 5.40 % at 72, of what is in the RRIF on January 1."""
    results = _run(_adult(birth_year=1952, gross_income=60_000, retirement_age=73,
                          rrsp_balance=40_000))
    first, second = (r.forced_rrif_withdrawal for r in results[:2])
    assert first > 2_000 and second > 2_000 and first != second
    assert results[1].gis_income == pytest.approx(gis_benefit(second, year=2025))


def test_only_the_one_who_stops_working_is_estimated():
    """The other's pension of last year stays as it was."""
    results = _run(_just_retired(60_000, pension_income_annual=2_000),
                   _adult("spouse", pension_income_annual=6_000))
    each = gis_benefit(8_000, year=2025, spouse_on_oas=True)
    assert results[1].gis_income == pytest.approx(2 * each)


def test_the_pay_of_the_other_one_still_counts():
    results = _run(_just_retired(60_000), _adult("spouse", gross_income=30_000, retirement_age=80))
    expected = gis_benefit(20_000, year=2025, spouse_on_oas=False,
                           full_oas=get_oas_annual_max(2025))
    assert results[1].gis_income == pytest.approx(expected)


def test_an_rrsp_deduction_taken_on_the_pay_does_not_lower_the_estimate():
    results = _run(_just_retired(60_000, rrsp_room_accumulated=9_000, pension_income_annual=6_000),
                   savings_rate=0.15)
    assert sum(claim["amount"] for claim in results[0].deduction_claims) > 1_000
    assert results[1].gis_income == pytest.approx(gis_benefit(6_000, year=2025))


def test_the_first_year_uses_what_is_known_in_january():
    results = _run(_adult(pension_income_annual=3_000), savings=50_000, interest=0.02)
    assert results[0].gis_income == pytest.approx(gis_benefit(3_000 + 1_000, year=2024))


def test_the_first_year_counts_the_pay_of_who_still_works():
    results = _run(_adult(), _adult("spouse", gross_income=30_000, retirement_age=80))
    expected = gis_benefit(20_000, year=2024, spouse_on_oas=False,
                           full_oas=get_oas_annual_max(2024))
    assert results[0].gis_income == pytest.approx(expected)


def test_the_first_year_does_not_read_its_own_withdrawals():
    results = _run(_adult(rrsp_balance=100_000), spending=30_000)
    assert results[0].drawdown_taxable > 5_000
    assert results[0].gis_income == pytest.approx(gis_benefit(0, year=2024))


def test_the_first_year_counts_the_rrif_minimum_the_rent_the_reserve_and_the_deposit():
    rental = {"gross_rent_annual": 9_000, "expenses_annual": 8_000,
              "mortgage_interest_annual": 0.0, "owner_roles": {"primary": 1.0}}
    home = {"id": "second_home", "value_share": 200_000, "acb_share": 200_000,
            "secured_share": 0.0, "net_equity": 200_000, "rental": rental}
    product = {"id": "hisa", "fund_amount": 10_000, "funding_source": "non_reg",
               "rate_schedule": [{"rate": 0.03}]}
    results = _run(_adult(birth_year=1951, rrsp_balance=20_000), savings=50_000,
                   properties=[home], deposit_product=product,
                   emergency_reserve_target_months=12, living_costs=20_000,
                   emergency_reserve_rate=0.03, emergency_reserve_held_in="non_reg",
                   emergency_reserve_instrument="hisa")
    known = results[0].forced_rrif_withdrawal + 1_000 + 300 + 600
    assert known > 2_500
    assert results[0].gis_income == pytest.approx(gis_benefit(known, year=2024))
