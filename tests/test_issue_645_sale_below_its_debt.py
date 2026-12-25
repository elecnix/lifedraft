"""Issue #645: what a property's sale doesn't cover is a bill of that year.

When the debt, the selling costs and the tax come to more than the price, the yearly
cash check pays the difference from the same sources as any other bill. The account never
goes below zero. Every case starts from a household document, with fabricated round numbers.
"""
import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "lifedraft" / "single-run-two-adult" / "input.json"
STEPS = pytest.mark.parametrize("step", ["yearly", "monthly"])
SALE = 2028


def household(owing=None, *, price=100_000, cost=None, selling_costs=0, step="yearly",
              line=0, savings=0, reserve=False, budget=200_000, change=None):
    """Two adults who work and spend more than they earn, without growth. In 2028 they sell
    a cottage worth ``price``, with ``owing`` left on its mortgage. None has no cottage.
    ``line`` is the room on their line of credit and ``savings`` their only account."""
    doc = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def money(amount):
        return {"amount": amount, "as_of": doc["as_of"]}

    doc["assumptions"].update(
        time_step=step, return_model={"type": "fixed", "rate": 0.0}, savings_rate=0.0,
        inflation=0.0, salary_growth=0.0)
    if not reserve:
        del doc["assumptions"]["emergency_reserve"]
    for account in doc["accounts"]:
        if account["kind"] != "resp":
            account["balance"] = money(0)
        if account["kind"] == "non_reg":
            account.update(balance=money(savings), acb=savings)
    doc["liabilities"] = [debt for debt in doc["liabilities"] if debt["kind"] != "heloc"]
    for debt in doc["liabilities"]:
        if debt["kind"] == "line_of_credit":
            debt.update(limit=line, rate=0.0)
    if budget is None:
        del doc["household_budget"]
    else:
        doc["household_budget"] = {"annual_living_costs": budget}
    owner = doc["properties"][0]["owner"]
    if owing is not None:
        doc["properties"].append({
            "id": "cottage", "owner": owner, "kind": "recreational", "value": money(price),
            "acb": price if cost is None else cost,
            "designated_principal_residence_years": [],
            "sale": {"date": f"{SALE}-06-30", "selling_costs": selling_costs}})
        doc["liabilities"].append({
            "id": "cottage_mortgage", "owner": owner, "kind": "mortgage",
            "balance": money(owing), "rate": 0.045, "rate_type": "fixed",
            "amortization": {"years": 25, "payment_monthly": 700},
            "renewal_date": "2030-09-01", "term_start_date": "2023-09-01",
            "collateral": "cottage"})
    if change:
        change(doc)
    return doc


def run(doc, years=6):
    """``{year: result}``"""
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    config.projection_years = years
    results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    return {config.start_year + n: r for n, r in enumerate(results)}


def unpaid(result):
    return result.solvency_shortfall - result.solvency_covered


def never_below_zero(results):
    return all(r.non_reg_balance >= -1e-6 and r.non_reg_acb >= -1e-6 for r in results.values())


@STEPS
@pytest.mark.parametrize("owing, bill", [(117_000, 17_000), (140_000, 40_000)])
def test_the_line_of_credit_pays_what_the_sale_does_not(owing, bill, step):
    even = run(household(100_000, line=900_000, step=step))
    sold = run(household(owing, line=900_000, step=step))
    assert sold[SALE].credit_facility_balance - even[SALE].credit_facility_balance == (
        pytest.approx(bill))
    assert sold[SALE].non_reg_balance == pytest.approx(even[SALE].non_reg_balance)
    assert never_below_zero(sold) and not sold[SALE].ruined
    assert sold[SALE].sale_bill == pytest.approx(bill)
    assert [r.sale_bill for year, r in sold.items() if year != SALE] == [0] * 5


@STEPS
def test_what_nothing_can_pay_is_reported(step):
    even, sold = run(household(100_000, step=step)), run(household(140_000, step=step))
    assert unpaid(sold[SALE]) - unpaid(even[SALE]) == pytest.approx(40_000)
    assert sold[SALE].ruined and never_below_zero(sold)


def test_savings_pay_the_bill_and_the_household_is_not_out_of_money():
    sold = run(household(140_000, savings=900_000))
    even = run(household(100_000, savings=900_000))
    assert even[SALE].non_reg_balance - sold[SALE].non_reg_balance == pytest.approx(40_000)
    assert not any(r.ruined for r in sold.values())


def test_the_selling_costs_and_the_tax_are_in_the_bill():
    """The price is above the debt, but it doesn't pay the costs and the tax too."""
    sold = run(household(90_000, cost=20_000, selling_costs=5_000, line=900_000))[SALE]
    assert sold.sale_disposition_tax > 5_000
    assert sold.sale_proceeds_invested == 0
    assert sold.sale_bill == pytest.approx(
        90_000 + 5_000 + sold.sale_disposition_tax - 100_000)


def test_a_sale_that_pays_everything_makes_no_bill():
    sold = run(household(80_000, line=900_000))[SALE]
    assert (sold.sale_bill, sold.sale_proceeds_invested) == (0, pytest.approx(20_000))


@STEPS
def test_the_home_sold_for_less_than_its_debt_makes_a_bill(step):
    """It is worth 425,000 and loses a fifth of its value each year: 272,000 in 2028."""
    def sell(doc):
        doc["properties"][0].update(
            value={"amount": 425_000, "as_of": doc["as_of"]}, acb=425_000,
            appreciation_rate=-0.2, sale={"date": f"{SALE}-06-30", "selling_costs": 0})
    sold = run(household(line=900_000, step=step, change=sell))
    bill = sold[SALE].principal_sale_discharged_debt - 425_000 * 0.8 ** 2
    assert bill > 10_000
    assert sold[SALE].sale_bill == pytest.approx(bill)
    assert sold[SALE].principal_sale_proceeds_invested == 0
    assert never_below_zero(sold)


def test_the_bill_leaves_the_savings_and_their_cost_alone():
    """The line of credit pays it. A second cottage sold that year adds 20,000 at cost."""
    def second(doc):
        cottage, debt = doc["properties"][-1], doc["liabilities"][-1]
        doc["properties"].append({**cottage, "id": "cabin"})
        doc["liabilities"].append({
            **debt, "id": "cabin_mortgage", "collateral": "cabin",
            "balance": {"amount": 80_000, "as_of": doc["as_of"]}})
        next(a for a in doc["accounts"] if a["kind"] == "non_reg")["acb"] = 450_000
    sold, even = (run(household(owing, savings=900_000, line=900_000, change=second))[SALE]
                  for owing in (140_000, 100_000))
    assert sold.sale_proceeds_invested == even.sale_proceeds_invested == pytest.approx(20_000)
    assert sold.non_reg_balance == pytest.approx(even.non_reg_balance)
    assert sold.non_reg_acb == pytest.approx(even.non_reg_acb)
    assert sold.credit_facility_balance - even.credit_facility_balance == (
        pytest.approx(40_000))
    assert (sold.sale_bill, even.sale_bill) == (pytest.approx(40_000), 0)


def test_the_bill_counts_without_declared_living_costs():
    sold = run(household(900_000, budget=None))
    assert sold[SALE].solvency_engaged and sold[SALE].ruined
    assert never_below_zero(sold)


@STEPS
def test_the_income_pays_first_then_the_reserve_then_the_line(step):
    def tfsa(doc):
        doc["assumptions"]["emergency_reserve"]["rate"] = 0.0
        next(a for a in doc["accounts"] if a["id"] == "p1_tfsa")["balance"]["amount"] = 40_000
    results = run(household(280_000, step=step, budget=60_000, reserve=True, line=900_000,
                            change=tfsa))
    before, sold = results[SALE - 1], results[SALE]
    assert before.solvency_shortfall == 0 and before.emergency_reserve_balance > 0
    assert before.emergency_reserve_balance < sold.solvency_shortfall
    assert sold.emergency_reserve_balance == 0
    assert sold.credit_facility_balance == pytest.approx(
        sold.solvency_shortfall - before.emergency_reserve_balance)
    assert not sold.ruined
    assert sold.solvency_shortfall < sold.sale_bill == pytest.approx(180_000)


def shipped_with_a_cottage(owing):
    """The shipped household, with a cottage worth 100,000 in place of its line of credit
    on the home, and no new savings."""
    doc = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    built = household(owing)
    doc["assumptions"]["savings_rate"] = 0.0
    doc["properties"] = built["properties"]
    doc["liabilities"] = [d for d in doc["liabilities"] if d["kind"] != "heloc"
                          ] + built["liabilities"][-1:]
    return doc


def test_the_plan_that_cannot_pay_is_out_of_money_from_the_year_of_the_sale():
    sold = run(shipped_with_a_cottage(900_000))
    assert not sold[SALE - 1].ruined and sold[SALE].ruined
    assert unpaid(sold[SALE]) > 100_000
    assert sold[SALE].non_reg_balance == pytest.approx(0, abs=0.01)
    assert never_below_zero(sold)
    assert sold[SALE].sale_bill == pytest.approx(800_000)


def test_the_plan_that_can_pay_keeps_what_the_bill_leaves():
    sold = run(shipped_with_a_cottage(300_000))
    assert unpaid(sold[SALE]) == pytest.approx(0, abs=0.01) and not sold[SALE].ruined
    paid = {e["source"]: e["gross_drawn"] - e["tax"]
            for e in sold[SALE].forced_liquidation_events}
    assert list(paid) == ["emergency_reserve", "revolving_credit", "non_reg"]
    assert sum(paid.values()) == pytest.approx(sold[SALE].solvency_shortfall)
    assert never_below_zero(sold)
    assert sold[SALE].sale_bill == pytest.approx(200_000)
