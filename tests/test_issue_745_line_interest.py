"""Issue #745: a line of credit's interest is added to it only while there is room.

The rest is a bill of the year. Every amount is calculated by hand. The household of
``calculator_household`` spends far more than it earns, so it draws its whole line in 2026,
and any other dollar comes out of a tax-free account. Most tests add a trip in 2026, the
size of the draw they need.
"""
import pytest

from calculator_household import (
    HOME, SELL, SELLING_COSTS, START, both, household, money, run, sell_the_home)
from liquidation_waterfall import pay_was_not_counted, summarize_solvency, unchecked_reason
from objective import MAX_PROBABILITY_SUCCESS

STEPS = pytest.mark.parametrize("step", ["yearly", "monthly"])
SECURED = pytest.mark.parametrize("secured", [True, False], ids=["secured", "unsecured"])
LIMIT, INTEREST = 100_000, 7_000


def line(limit=LIMIT, rate=0.07, secured=True):
    return {"id": "line", "owner": both(), "kind": "line_of_credit", "balance": money(0),
            "rate": rate, "rate_type": "variable", "limit": limit,
            "collateral": "principal_residence" if secured else None}


def mortgage(balance):
    """Its payments are the interest, to within a few dollars."""
    return {"id": "home_loan", "owner": both(), "kind": "mortgage", "balance": money(balance),
            "rate": 0.045, "rate_type": "fixed",
            "amortization": {"years": 25, "payment_monthly": round(balance * 0.045 / 12)},
            "renewal_date": "2030-09-01", "term_start_date": "2025-09-01",
            "collateral": "principal_residence"}


def spend(doc, amount, year=START):
    doc["cash_flows"].append({
        "id": f"trip_{year}", "owner": None, "date": f"{year}-08-01", "amount": -amount,
        "tax_treatment": "tax_free", "description": "a trip"})
    return doc


def savings(doc, amount):
    for account in doc["accounts"]:
        if account["kind"] == "tfsa":
            account["balance"] = money(amount)
    return doc


def undeclared(doc):
    """Nobody knows what is left of this household's pay."""
    del doc["household_budget"]
    return doc


def pays_its_way(*loans):
    """Declared living costs of 1,000, so the pay covers everything but a large trip."""
    doc = household(loans=loans)
    doc["household_budget"] = {"annual_living_costs": 1_000}
    return doc


@STEPS
@SECURED
def test_a_full_line_takes_no_more_interest(secured, step):
    paid, free = (run(spend(household(loans=[line(rate=rate, secured=secured)]), LIMIT),
                      time_step=step) for rate in (0.07, 0.0))
    for year in range(START, START + 10):
        assert paid[year].credit_facility_balance == pytest.approx(LIMIT), year
        assert free[year].total_tfsa - paid[year].total_tfsa == (
            pytest.approx(INTEREST * (year - START), abs=0.01)), year


@STEPS
@SECURED
def test_the_interest_fills_the_line_and_only_the_rest_is_a_bill(secured, step):
    """90,000 drawn. 6,300 of interest fits in 2027. In 2028, 3,700 of 6,741 fits."""
    doc = undeclared(household(loans=[line(secured=secured)]))
    years = run(spend(doc, trip_that_draws(90_000)), time_step=step)
    assert [round(years[y].credit_facility_balance) for y in range(2026, 2030)] == [
        90_000, 96_300, 100_000, 100_000]
    assert [round(years[y].line_interest_bill) for y in range(2026, 2030)] == [
        0, 0, 3_041, 7_000]


def trip_that_draws(amount):
    """The pay of both adults, after tax, and ``amount`` more."""
    pay = run(spend(undeclared(household()), 1), years=1)[START].after_tax_income
    return pay + amount


@STEPS
def test_interest_stays_on_a_line_with_enough_room(step):
    doc = spend(undeclared(household(loans=[line()])), trip_that_draws(20_000))
    years = run(doc, time_step=step)
    for year in range(START, START + 10):
        assert years[year].credit_facility_balance == pytest.approx(
            20_000 * 1.07 ** (year - START)), year
        assert years[year].line_interest_bill == 0


@SECURED
def test_a_home_that_loses_value_leaves_no_room_for_the_interest(secured):
    """The home loses 10% a year, so 80% of it is 468,000 in 2027, 421,200 in 2028 and
    379,080 in 2029. The mortgage and the line together owe more than that from 2028 on,
    and the line stays under its own limit of 100,000."""
    doc = undeclared(household(loans=[mortgage(400_000), line(secured=secured)]))
    doc["properties"][0]["appreciation_rate"] = -0.10
    years = run(spend(doc, trip_that_draws(50_000)), years=4)
    for year, limit in ((2027, 468_000), (2028, 421_200), (2029, 379_080)):
        owed = years[year - 1].credit_facility_balance
        over = years[year].mortgage_balance + owed > limit
        assert over == (year > 2027) and owed * 1.07 < LIMIT
        assert years[year].line_interest_bill == pytest.approx(
            owed * 0.07 if secured and over else 0), year


def test_a_home_equity_line_takes_its_part_of_the_room_first():
    """The same home, with 330,000 owed on a home-equity line and no mortgage. Both lines
    owe 430,000 at the end of 2026 and 437,000 at the end of 2027."""
    home_equity = {**line(330_000), "id": "home_equity", "kind": "heloc", "readvanceable": False,
                   "balance": money(330_000), "capitalize_interest": False,
                   "deductibility": {"investment_portion": 0.0, "personal_portion": 1.0}}
    doc = undeclared(household(loans=[home_equity, line(150_000)]))
    doc["properties"][0]["appreciation_rate"] = -0.10
    years = run(spend(doc, trip_that_draws(LIMIT)), years=3)
    assert years[2027].heloc_balance == 330_000
    assert years[2027].credit_facility_balance == pytest.approx(107_000)
    assert years[2027].line_interest_bill == 0
    assert years[2028].line_interest_bill == pytest.approx(107_000 * 0.07)


@STEPS
def test_the_bill_costs_exactly_the_interest_when_living_costs_are_unknown(step):
    """The pay is far larger than the bill, and nobody knows what is left of it."""
    trip = trip_that_draws(LIMIT)
    paid, free = (run(spend(undeclared(household(loans=[mortgage(200_000), line(rate=rate)])),
                            trip), years=4, time_step=step) for rate in (0.07, 0.0))
    for year, owed in ((2027, 7_000), (2028, 14_000), (2029, 21_000)):
        assert paid[year].solvency_engaged and paid[year].living_costs_known is False
        assert paid[year].solvency_shortfall == pytest.approx(INTEREST)
        assert free[year].total_tfsa - paid[year].total_tfsa == pytest.approx(owed)


@STEPS
def test_the_pay_covers_the_interest_when_living_costs_are_declared(step):
    doc = spend(pays_its_way(line()), trip_that_draws(LIMIT))
    years = run(doc, years=4, time_step=step)
    assert years[2026].credit_facility_balance == pytest.approx(LIMIT)
    for year in (2027, 2028, 2029):
        assert years[year].line_interest_bill == pytest.approx(INTEREST)
        assert years[year].solvency_shortfall == 0


def retired(doc):
    """Both adults, before the first year."""
    for person in doc["people"]:
        if person["id"] in ("p1", "p2"):
            person["birth_date"] = "1956-03-14"
    for choice in doc["decisions"]["retirement_age"]:
        choice["candidate_ages"] = [65]
    return jobs_end(doc, 2025)


def jobs_end(doc, year):
    for person in doc["people"]:
        if person["id"] in ("p1", "p2"):
            for income in person["incomes"]:
                income["to"] = f"{year}-12-31"
    return doc


def sell_a_cottage(doc, owed, year):
    """Worth 100,000. Its payments only cover the interest on ``owed``."""
    doc["properties"].append({
        "id": "cottage", "owner": both(), "kind": "recreational", "value": money(100_000),
        "acb": 100_000, "designated_principal_residence_years": [],
        "sale": {"date": f"{year}-06-30", "selling_costs": 0}})
    doc["liabilities"].append({**mortgage(owed), "id": "cottage_loan",
                               "collateral": "cottage"})
    return doc


@STEPS
def test_a_retired_household_pays_the_interest(step):
    paid, free = (run(spend(retired(household(loans=[line(rate=rate)])), 300_000), years=4,
                      time_step=step) for rate in (0.07, 0.0))
    assert paid[2026].any_retired and paid[2026].credit_facility_balance == pytest.approx(LIMIT)
    assert paid[2029].credit_facility_balance == pytest.approx(LIMIT)
    assert free[2029].total_tfsa - paid[2029].total_tfsa == pytest.approx(3 * INTEREST, abs=1)


@STEPS
def test_a_year_checked_only_for_the_interest_proves_nothing_else(step):
    """Two retired adults declare no living costs, so nothing charges their mortgage. With 1
    dollar of living costs, it is charged, and they run out of money in 2028."""
    def run_with(budget):
        doc = retired(undeclared(household(loans=[mortgage(300_000), line()])))
        if budget is not None:
            doc["household_budget"] = {"annual_living_costs": budget}
        return list(run(spend(savings(doc, 140_000), 130_000), years=3,
                        time_step=step).values())
    known, unknown, zero = run_with(1), run_with(None), run_with(0)
    assert [r.ruined for r in known] == [False, False, True]
    assert unchecked_reason(known) is None
    for years in (unknown, zero):
        assert [r.solvency_shortfall for r in years[1:]] == pytest.approx([INTEREST] * 2)
        assert not any(r.ruined for r in years)
        reason = unchecked_reason(years)
        assert reason.startswith(
            "2 of 3 projection years were checked only for the interest that a line of "
            "credit had no room for: they have no declared working-life costs above zero")
        assert "Other payments such as a mortgage's were left out." in reason
        assert not pay_was_not_counted(reason)


@STEPS
def test_the_sale_of_the_home_repays_a_full_line_with_its_interest(step):
    years = run(sell_the_home(spend(household(loans=[line()]), LIMIT)), time_step=step)
    assert years[SELL - 1].credit_facility_balance == pytest.approx(LIMIT)
    assert years[SELL].principal_sale_discharged_debt == pytest.approx(LIMIT + INTEREST)
    assert years[SELL].principal_sale_proceeds_invested == pytest.approx(
        HOME - SELLING_COSTS - LIMIT - INTEREST)
    for year in range(SELL, START + 10):
        assert years[year].credit_facility_balance == years[year].line_interest_bill == 0


@STEPS
def test_interest_that_nothing_can_pay_is_reported_every_year(step):
    doc = savings(undeclared(household(loans=[line()])), 0)
    years = run(spend(doc, trip_that_draws(LIMIT)), years=4, time_step=step)
    for year in (2027, 2028, 2029):
        assert years[year].ruined and years[year].credit_facility_balance == LIMIT
        assert years[year].solvency_shortfall - years[year].solvency_covered == (
            pytest.approx(INTEREST))
    assert summarize_solvency(list(years.values()))["uncovered_shortfall"] == (
        pytest.approx(3 * INTEREST))


def test_the_interest_comes_on_top_of_a_cost_of_the_same_year():
    """A trip that all the pay covers in 2027 doesn't pay the interest too."""
    doc = undeclared(household(loans=[line()]))
    years = run(spend(spend(doc, trip_that_draws(LIMIT)), 5_000, 2027), years=2)
    assert years[2027].solvency_shortfall == pytest.approx(INTEREST)


def test_the_reports_say_that_the_pay_was_not_counted_for_the_interest():
    doc = savings(undeclared(household(loans=[line()])), 0)
    years = list(run(spend(doc, trip_that_draws(LIMIT)), years=4).values())
    reason = unchecked_reason(years)
    assert pay_was_not_counted(reason)
    assert ("so your pay wasn't counted to pay the $7,000 of interest that your line of credit "
            "had no room for in projection year 2, a bill that comes back every year without "
            "room") in reason
    assert "property" not in reason and "Add them to get a firm answer." in reason
    assert MAX_PROBABILITY_SUCCESS.evaluate(years, {}) == 0.0


def test_the_reports_name_both_bills_when_a_property_is_sold_too():
    """The cottage's sale in 2028 is 35,000 short. The savings pay the first year of
    interest, and not both bills of 2028."""
    doc = undeclared(savings(household(loans=[line()]), 20_000))
    sell_a_cottage(doc, 135_000, 2028)
    cottage_payments = 12 * doc["liabilities"][-1]["amortization"]["payment_monthly"]
    years = run(spend(doc, trip_that_draws(LIMIT) - cottage_payments), years=4)
    assert [year for year in years if years[year].ruined] == [2028, 2029]
    assert years[2028].sale_bill == pytest.approx(35_000, abs=10)
    assert years[2028].solvency_shortfall == pytest.approx(35_000 + INTEREST, abs=10)
    assert ("to pay the $35,000 that a property's sale in projection year 3 didn't cover "
            "and the $7,000 of interest that your line of credit had no room for in "
            "projection year 2, a bill") in unchecked_reason(list(years.values()))


def test_the_reports_say_that_the_interest_was_checked():
    years = run(spend(undeclared(household(loans=[line()])), trip_that_draws(LIMIT)), years=4)
    assert ("so only the dated expenses, purchases, property costs and the interest that a "
            "line of credit had no room for were checked.") in unchecked_reason(
                list(years.values()))


@pytest.mark.parametrize("last_pay, certain", [(2026, True), (2027, False)])
def test_a_ruin_is_certain_only_when_no_pay_could_have_paid_a_bill(last_pay, certain):
    """Two accounts hold 20,000: enough for 2027 and 2028. When the jobs end in 2027, that
    year's pay might have paid its interest, and the savings would last through 2029."""
    doc = jobs_end(savings(undeclared(household(loans=[line()])), 10_000), last_pay)
    years = list(run(spend(doc, trip_that_draws(LIMIT)), years=4).values())
    assert [r.ruined for r in years] == [False, False, False, True]
    assert (years[1].after_tax_income <= 0) == certain and years[3].after_tax_income <= 0
    assert pay_was_not_counted(unchecked_reason(years)) != certain


@pytest.mark.parametrize("amount, met", [(2_000_000, 1.0), (0, 0.0)])
def test_interest_that_savings_paid_is_not_a_missed_target(amount, met):
    """A cottage's sale fills the line in 2026. One adult retires in 2040 and the other in
    2042. The interest is due every year, before and after."""
    doc = sell_a_cottage(savings(undeclared(household(loans=[line()])), amount), 200_000, 2026)
    for choice in doc["decisions"]["retirement_age"]:
        choice["candidate_ages"] = [60]
    years = list(run(doc, years=16).values())
    assert years[0].credit_facility_balance == pytest.approx(LIMIT)
    assert not years[12].any_retired and years[15].any_retired
    assert all(r.line_interest_bill == pytest.approx(INTEREST) for r in years[1:])
    assert MAX_PROBABILITY_SUCCESS.evaluate(years, {}) == met
