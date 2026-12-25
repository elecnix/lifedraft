"""Issue #327: which of last year's income lowers the Guaranteed Income Supplement.

The government uses the net income of the tax return. It counts pensions, pay, rent, RRSP
withdrawals, "taxable interest, dividends and capital gains", and neither the OAS nor the GIS:
https://www.canada.ca/en/services/benefits/publicpensions/old-age-security/guaranteed-income-supplement/eligibility.html
A TFSA withdrawal is no income at all:
https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/tax-free-savings-account/what.html
"""
import pytest

from countries.canada.gis import gis_benefit, income_by_adult
from countries.canada.retirement import get_oas_annual_max
from simulation import FamilySimulation, SimulationConfig

FULL = gis_benefit(0, year=2025)


def _config(*, spending=0.0, savings=0.0, cost=None, person=None, yields=None, rate=0.0, **fields):
    """One retired adult of 69 in 2024, without any income unless it is declared."""
    accounts = {"non_reg": {"balance": savings, "cost_basis": savings if cost is None else cost,
                            "yield": yields or {}}}
    return SimulationConfig(**{**dict(
        projection_years=2, start_year=2024, investment_return=rate, non_reg_yield_rate=0.0,
        inflation=0.0, salary_growth=0.0, savings_rate=0.0, house_value=0, mortgage_balance=0,
        margin_available=0, children=[],
        family_members=[{"role": "primary", "gross_income": 0, "birth_year": 1955,
                         "retirement_age": 65, "cpp_monthly_estimated": 0,
                         "pension_income_annual": 0, **(person or {})}],
        portfolio_data={"accounts": accounts},
        retirement_data={"spending_target": spending}), **fields})


def _run(*, readvance=False, time_step="yearly", **config):
    cfg = _config(**config)
    cfg.time_step = time_step
    return FamilySimulation(cfg, use_readvanceable=readvance).run()


def _counted(results):
    """Last year's income, read back from the supplement of 2025 (below 2,000)."""
    return (FULL - results[1].gis_income) * 2


def test_someone_without_income_receives_the_maximum():
    assert _run()[1].gis_income == pytest.approx(FULL)


def test_a_pension_and_the_qpp_count():
    results = _run(person={"cpp_monthly_estimated": 50, "pension_income_annual": 900})
    assert _counted(results) == pytest.approx(1_500)


def test_the_oas_and_the_gis_do_not_count():
    results = _run()
    assert results[0].oas_income > 8_000
    assert _counted(results) == pytest.approx(0)
    longer = _run(projection_years=3)
    assert longer[1].gis_income == pytest.approx(FULL)
    assert longer[2].gis_income == pytest.approx(gis_benefit(0, year=2026))


def test_a_withdrawal_from_a_tfsa_does_not_count():
    results = _run(spending=40_000, person={"tfsa_balance": 100_000})
    assert results[0].drawdown_income > 10_000
    assert results[1].gis_income == pytest.approx(FULL)


def test_a_withdrawal_from_an_rrsp_counts_in_full():
    results = _run(spending=40_000, person={"rrsp_balance": 100_000})
    drawn = results[0].drawdown_taxable
    assert drawn == pytest.approx(results[0].drawdown_income) and drawn > 10_000
    assert results[1].gis_income == pytest.approx(gis_benefit(drawn, year=2025))


def test_the_minimum_taken_out_of_a_rrif_counts():
    """5.40 % of the balance of January 1 for someone who was then 72."""
    results = _run(person={"birth_year": 1951, "rrsp_balance": 30_000})
    assert results[0].forced_rrif_withdrawal == pytest.approx(1_620)
    assert _counted(results) == pytest.approx(1_620)


def test_the_minimum_taken_out_of_a_lif_counts():
    """The locked-in account becomes a LIF at 71, and the first minimum is due a year later."""
    results = _run(lira_data={"balance": 30_000, "birth_year": 1953, "jurisdiction": "quebec",
                              "reference_rate": 0.06},
                   person={"birth_year": 1953}, projection_years=3)
    assert results[1].lif_withdrawal > 1_000
    assert results[2].gis_income == pytest.approx(
        gis_benefit(results[1].lif_withdrawal, year=2026))


def test_half_of_the_gain_on_savings_that_are_sold_counts():
    """Savings of 100,000 that cost 60,000: 40 % of each dollar sold is gain."""
    results = _run(spending=40_000, savings=100_000, cost=60_000)
    sold = results[0].drawdown_income
    assert sold > 10_000
    assert results[1].gis_income == pytest.approx(gis_benefit(sold * 0.40 / 2, year=2025))


@pytest.mark.parametrize("kind, counted", [
    ("interest", 1.00), ("foreign_income", 1.00), ("eligible_dividends", 1.38),
    ("non_eligible_dividends", 1.15), ("capital_gains", 0.50), ("return_of_capital", 0.0)])
@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_what_savings_pay_each_year_counts_as_on_the_tax_return(kind, counted, time_step):
    """1,000 paid by savings of 50,000. Dividends count at 138 % or 115 %:
    https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/about-your-tax-return/tax-return/completing-a-tax-return/personal-income/line-12000-taxable-amount-dividends-eligible-other-than-eligible-taxable-canadian-corporations.html
    """
    results = _run(savings=50_000, yields={kind: 0.02}, rate=0.02, time_step=time_step)
    assert _counted(results) == pytest.approx(1_000 * counted)


def test_the_interest_of_an_emergency_reserve_counts():
    results = _run(savings=50_000, emergency_reserve_target_months=12, living_costs=20_000,
                   emergency_reserve_rate=0.03, emergency_reserve_held_in="non_reg",
                   emergency_reserve_instrument="hisa")
    assert results[0].emergency_reserve_balance == pytest.approx(20_600)
    assert _counted(results) == pytest.approx(600)


def test_the_interest_of_a_bank_deposit_counts():
    product = {"id": "hisa", "fund_amount": 40_000, "funding_source": "non_reg",
               "rate_schedule": [{"rate": 0.03}]}
    results = _run(savings=50_000, deposit_product=product)
    assert _counted(results) == pytest.approx(1_200)


def _property(**fields):
    return {"id": "second_home", "value_share": 200_000, "acb_share": 197_000,
            "secured_share": 0.0, "net_equity": 200_000, **fields}


def test_rent_counts_after_its_expenses():
    rental = {"gross_rent_annual": 9_000, "expenses_annual": 7_500,
              "mortgage_interest_annual": 0.0, "owner_roles": {"primary": 1.0}}
    results = _run(properties=[_property(rental=rental)])
    assert results[0].net_rental_income == pytest.approx(1_500)
    assert _counted(results) == pytest.approx(1_500)


SALE = {"year": 2024, "selling_costs": 0.0, "owner_roles": {"primary": 1.0},
        "designated_principal_residence_years": []}


def test_half_of_the_gain_on_a_second_home_that_is_sold_counts():
    results = _run(properties=[_property(sale=SALE)])
    assert results[0].realized_capital_gains == pytest.approx(3_000)
    assert _counted(results) == pytest.approx(1_500)


def test_the_cca_taken_back_at_a_sale_counts_in_full():
    """Sold for its cost of 197,000, with 196,000 left to depreciate: 1,000 comes back."""
    rental = {"gross_rent_annual": 0, "expenses_annual": 0, "mortgage_interest_annual": 0.0,
              "owner_roles": {"primary": 1.0},
              "cca": {"capital_cost": 197_000, "opening_ucc": 196_000, "rate": 0.04}}
    results = _run(properties=[_property(value_share=197_000, net_equity=197_000,
                                         rental=rental, sale=SALE)])
    assert _counted(results) == pytest.approx(1_000)


@pytest.mark.parametrize("designated, counted", [([], 1_500), ([{"from": "2020-01-01", "to": "2024-12-31"}], 0)])
def test_the_gain_on_the_home_counts_only_when_it_is_taxable(designated, counted):
    sale = {**SALE, "designated_principal_residence_years": designated,
            "value_share": 200_000, "acb_share": 197_000}
    results = _run(house_value=200_000, principal_sale=sale)
    assert results[0].principal_sale_realized_gain == pytest.approx(3_000)
    assert _counted(results) == pytest.approx(counted)


def _with_a_working_spouse(pay, **fields):
    """The primary works on, and the spouse of 69 receives the supplement."""
    worker = {"role": "primary", "gross_income": pay, "birth_year": 1964, "retirement_age": 80,
              "cpp_monthly_estimated": 0, "pension_income_annual": 0,
              **fields.pop("worker", {})}
    spouse = {"role": "spouse", "gross_income": 0, "birth_year": 1955, "retirement_age": 65,
              "cpp_monthly_estimated": 0, "pension_income_annual": 0}
    return _run(family_members=[worker, spouse], **fields)


def _paid_to_the_spouse(counted):
    return gis_benefit(counted, year=2025, spouse_on_oas=False, full_oas=get_oas_annual_max(2025))


@pytest.mark.parametrize("pay, counted", [(5_000, 0), (14_000, 4_500), (30_000, 20_000)])
def test_part_of_last_years_pay_does_not_count(pay, counted):
    results = _with_a_working_spouse(pay)
    assert results[0].employment_income == pay
    assert results[1].gis_income == pytest.approx(_paid_to_the_spouse(counted))


def test_an_rrsp_deduction_lowers_the_income_that_counts():
    """30,000 of pay counts for 20,000, less what went into the RRSP."""
    results = _with_a_working_spouse(30_000, worker={"rrsp_room_accumulated": 5_000},
                                     savings_rate=5 / 30)
    deducted = sum(claim["amount"] for claim in results[0].deduction_claims)
    assert deducted > 500
    assert results[1].gis_income == pytest.approx(_paid_to_the_spouse(20_000 - deducted))


def test_the_earnings_of_an_unused_resp_count():
    """Its 1,500 of earnings can't go into an RRSP without room, so they are taxed."""
    child = {"role": "child_a", "birth_year": 1996}
    results = _run(children=[child], resp_current_balance=11_500,
                   resp_composition={"total_contributions": 10_000, "total_cesg_received": 0,
                                     "total_qesi_received": 0, "investment_earnings": 1_500})
    assert results[0].resp_aip_tax > 0
    assert _counted(results) == pytest.approx(1_500)


HOME = dict(house_value=500_000, mortgage_balance=100_000, mortgage_rate=0.05, heloc_rate=0.06,
            amortization_years=10, margin_available=200_000, savings=10_000, non_reg_yield_rate=0.04,
            readvance=True)


def _paid_in_the_second_year(results):
    """4 % of what was there on January 1, and of what the line bought that year."""
    first, second = results[:2]
    bought = second.sm_investment_cost_basis - first.sm_investment_cost_basis
    assert bought > 5_000
    return 0.04 * (first.non_reg_balance + first.sm_investment_balance + bought)


def test_what_savings_bought_with_borrowed_money_pay_counts():
    results = _run(yields={"interest": 0.04}, rate=0.04, projection_years=3,
                   **{**HOME, "non_reg_yield_rate": 0.0})
    assert results[2].gis_income == pytest.approx(
        gis_benefit(_paid_in_the_second_year(results), year=2026))


def test_the_interest_that_can_be_deducted_is_subtracted():
    """The spouse is paid on the worker's pay, plus what the savings pay, less the interest."""
    results = _with_a_working_spouse(30_000, yields={"interest": 0.04}, rate=0.04,
                                     projection_years=3, **HOME)
    interest = results[1].readvance_interest
    assert interest > 500
    counted = 20_000 + _paid_in_the_second_year(results) - interest
    assert results[2].gis_income == pytest.approx(gis_benefit(
        counted, year=2026, spouse_on_oas=False, full_oas=get_oas_annual_max(2026)))


@pytest.mark.parametrize("field", ["heloc_servicing_taxable", "loan_prepayment_taxable"])
def test_the_taxable_gain_on_savings_sold_to_pay_a_debt_counts(field):
    """Sold to pay the interest of a line of credit, or to repay a loan early."""
    from rule_registry import YearWorkingState
    year = YearWorkingState(year=0)
    setattr(year, field, 1_500.0)
    assert income_by_adult(year, {})["net_income"] == pytest.approx(1_500)


def test_the_interest_of_cash_in_a_non_registered_account_counts():
    """20,000 of stocks that pay 5 %, and 30,000 of cash at 2 %."""
    cash = {"balance": 30_000, "rate": 0.02}
    results = _run(savings=50_000, yields={"interest": 0.05}, rate=0.05, account_non_reg_cash=cash)
    assert results[0].gis_countable_income == pytest.approx(1_000 + 600)
    assert _counted(results) == pytest.approx(1_600)
    known_in_january = (gis_benefit(0, year=2024) - results[0].gis_income) * 2
    assert known_in_january == pytest.approx(1_600)
