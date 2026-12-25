"""Issue #824: a GIS paid on an estimate is recalculated with the year's actual income.

"At the end of the year, we will recalculate your benefit based on the actual income you
received [...]. We will determine how much you should have received and pay you any
difference owing, or collect any overpayment", form ISP-3041:
https://catalogue.servicecanada.gc.ca/apps/EForms/pdf/en/ISP-3041.pdf
"""
from dataclasses import replace

import pytest

from countries.canada.gis import gis_benefit
from countries.canada.retirement import get_oas_annual_max
from simulation import FamilySimulation, SimulationConfig


def _adult(role="primary", birth_year=1956, **fields):
    return {"role": role, "gross_income": 0, "birth_year": birth_year, "retirement_age": 60,
            "cpp_monthly_estimated": 0, "pension_income_annual": 0, **fields}


def _just_retired(**fields):
    """Earns 60,000 in 2024 and stops in 2025, at 69."""
    return _adult(gross_income=60_000, retirement_age=69, **fields)


def _run(*adults, spending=0.0, savings=0.0, interest=0.0, time_step="yearly", **fields):
    cfg = SimulationConfig(**{**dict(
        projection_years=4, start_year=2024, investment_return=interest, non_reg_yield_rate=0.0,
        inflation=0.0, salary_growth=0.0, savings_rate=0.0, house_value=0, mortgage_balance=0,
        margin_available=0, children=[], family_members=list(adults),
        portfolio_data={"accounts": {"non_reg": {
            "balance": savings, "cost_basis": savings, "yield": {"interest": interest}}}},
        retirement_data={"spending_target": spending}), **fields})
    cfg.time_step = time_step
    return FamilySimulation(cfg, use_readvanceable=False).run()


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_who_lives_off_an_rrsp_gives_back_all_of_the_estimated_supplement(time_step):
    results = _run(_just_retired(rrsp_balance=500_000), spending=40_000, time_step=time_step)
    full = gis_benefit(0, year=2025)
    assert results[1].drawdown_taxable > 23_000
    assert results[1].gis_income == pytest.approx(full)
    assert results[2].gis_income == 0
    assert [r.gis_correction for r in results] == pytest.approx([0, 0, -full, 0])


def test_the_household_pays_it_back_out_of_its_savings():
    results = _run(_just_retired(rrsp_balance=40_000, tfsa_balance=300_000), retirement_data={
        "spending_target": 30_000, "drawdown_order": ["rrsp", "tfsa", "non_reg"]})
    second, third = results[2:]
    owed = -second.gis_correction
    assert owed > 3_000
    assert second.gis_income > 5_000  # Received in full, and the debt is paid beside it.
    received = second.oas_income + second.gis_income - owed
    assert second.drawdown_net_delivered == pytest.approx(30_000 - received, abs=1)
    assert third.gis_correction == 0
    assert not second.ruined


def test_part_of_it_is_given_back_when_some_is_still_due():
    results = _run(_just_retired(rrsp_balance=500_000), spending=25_500)
    drawn = results[1].drawdown_taxable
    assert 1_000 < drawn < 10_000
    due = gis_benefit(drawn, year=2025)
    assert results[2].gis_correction == pytest.approx(due - results[1].gis_income)
    assert -results[1].gis_income < results[2].gis_correction < 0


def test_an_estimate_that_was_right_changes_nothing():
    results = _run(_just_retired(cpp_monthly_estimated=100))
    assert results[1].gis_income > 10_000
    assert [r.gis_correction for r in results] == pytest.approx([0] * 4)


def test_the_government_pays_what_an_estimate_missed():
    """The estimate keeps the 6,000 that the spouse took out of an RRSP in 2024."""
    results = _run(_just_retired(tfsa_balance=300_000), _adult("spouse", rrsp_balance=6_000),
                   retirement_data={"spending_target": 70_000,
                                    "drawdown_order": ["rrsp", "tfsa", "non_reg"]})
    couple = dict(year=2025, spouse_on_oas=True)
    assert results[0].drawdown_taxable == pytest.approx(6_000)
    assert results[1].gis_income == pytest.approx(2 * gis_benefit(6_000, **couple))
    assert results[1].gis_countable_income == 0
    assert results[2].gis_correction == pytest.approx(
        2 * (gis_benefit(0, **couple) - gis_benefit(6_000, **couple)))
    assert results[1].total_debt == 0


def test_last_years_income_stays_the_ceiling():
    """A pay of 5,000 doesn't count, so what comes out of the RRSP next year can't hurt."""
    results = _run(_just_retired(rrsp_balance=500_000) | {"gross_income": 5_000},
                   spending=40_000)
    assert results[1].gis_income == pytest.approx(gis_benefit(0, year=2025))
    assert results[2].gis_correction == 0


def test_a_couple_with_one_pensioner_is_recalculated_as_it_was_paid():
    results = _run(_just_retired(rrsp_balance=500_000), _adult("spouse", birth_year=1965),
                   spending=30_000)
    terms = dict(year=2025, spouse_on_oas=False, full_oas=get_oas_annual_max(2025))
    assert results[1].gis_income == pytest.approx(gis_benefit(0, **terms))
    assert results[2].gis_correction == pytest.approx(
        gis_benefit(results[1].gis_countable_income, **terms) - results[1].gis_income)
    assert results[2].gis_correction < -1_000


def test_nothing_is_recalculated_without_a_retirement():
    """Someone retired for years is paid on last year's income, which is already final."""
    results = _run(_adult(rrsp_balance=500_000), spending=25_000)
    assert results[1].drawdown_taxable > 0
    assert results[1].gis_correction < 0  # Of the first year, which had no last year.
    assert [r.gis_correction for r in results[2:]] == [0, 0]


def test_each_of_a_couple_settles_their_own_share_on_the_couples_income():
    results = _run(_just_retired(rrsp_balance=500_000), _adult("spouse"), spending=40_000)
    couple = dict(year=2025, spouse_on_oas=True)
    drawn = results[1].gis_countable_income
    assert 5_000 < drawn < 25_000
    each = gis_benefit(drawn, **couple) - gis_benefit(0, **couple)
    assert results[2].gis_correction == pytest.approx(2 * each)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_a_supplement_owed_when_the_projection_ends_comes_off_the_estate(time_step):
    """Whoever retires in the last year doesn't keep the money."""
    from objective import compute_after_tax_estate
    adult = _just_retired(rrsp_balance=500_000)
    results = _run(adult, spending=40_000, projection_years=2, time_step=time_step)
    full = gis_benefit(0, year=2025)
    assert results[-1].gis_correction_due == pytest.approx(-full)
    assert results[-1].total_debt == pytest.approx(full)
    cfg = {"property": {"house_value": 0}, "tax": {"province": "quebec", "start_year": 2024}}
    left = compute_after_tax_estate(results, cfg).net_estate
    without = replace(results[-1], total_debt=0.0)
    assert left == pytest.approx(
        compute_after_tax_estate([results[0], without], cfg).net_estate - full)


def test_the_debt_is_gone_once_it_is_paid():
    results = _run(_just_retired(rrsp_balance=500_000), spending=40_000)
    assert [r.total_debt for r in results] == pytest.approx([0, gis_benefit(0, year=2025), 0, 0])


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_the_first_year_is_settled_like_an_estimate(time_step):
    """Nobody declared last year's income. For someone retired for years, this year's is the
    best stand-in, and it holds what they took out of their RRSP."""
    results = _run(_adult(rrsp_balance=500_000), spending=40_000, time_step=time_step)
    full = gis_benefit(0, year=2024)
    assert results[0].drawdown_taxable > 23_000
    assert results[0].gis_income == pytest.approx(full)
    assert results[0].total_debt == pytest.approx(full)
    assert [r.gis_correction for r in results] == pytest.approx([0, -full, 0, 0])


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_a_first_year_of_pensions_alone_settles_nothing(time_step):
    results = _run(_adult(cpp_monthly_estimated=300, pension_income_annual=2_000),
                   time_step=time_step)
    assert 0 < results[0].gis_income < gis_benefit(0, year=2024)
    assert [r.gis_correction for r in results] == pytest.approx([0] * 4)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_a_first_year_with_a_spouse_who_works(time_step):
    """The pay of 20,000 counts for 10,000 from January, so only the RRSP is settled."""
    results = _run(_adult(rrsp_balance=500_000),
                   _adult("spouse", birth_year=1970, gross_income=20_000, retirement_age=65),
                   spending=40_000, time_step=time_step)
    terms = dict(year=2024, spouse_on_oas=False, full_oas=get_oas_annual_max(2024))
    actual = results[0].gis_countable_income
    assert actual > 11_000
    assert results[0].gis_income == pytest.approx(gis_benefit(10_000, **terms))
    assert results[1].gis_correction == pytest.approx(
        gis_benefit(actual, **terms) - gis_benefit(10_000, **terms))
