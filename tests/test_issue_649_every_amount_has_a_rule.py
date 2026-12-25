"""Issue #649: every dollar amount of the schema either grows or stays, for a reason.

The first list was made by reading, and it missed a field. This one is compared with the
schema itself: a new amount that is on neither list fails here until somebody says what
it means in a later year.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FILES = ["schema/input_schema.json", "schema/countries/canada/input_schema.json"]
MONEY = re.compile(r"/(money|signed_money|dated_amount)$")

GROWS_WITH_INFLATION = {
    "retirement_beliefs.spending_target", "household_budget.annual_living_costs",
    "expense_segment.amount", "gift.amount", "study_period.tuition",
    "contribution_strategy.deduct_later_bracket_target",
    "benefit_claim.cpp.monthly_amount",
    "benefit_entitlement.cpp.estimated_monthly_at_65",
    "tax_law_overrides.oas.annual_max_override",
    "rental_facts.gross_rent_annual", "rental_facts.expenses_annual",
    "property_carrying_costs.annual_amount",
}
WHEN_INDEXED = {"benefit_claim.employer_pension.annual_amount"}
FOLLOWS_PAY = {"income.amount", "income_override.amount"}

CONTRACT = "fixed by contract"
OWN_DATE = "one amount on its own date, in dollars of that date"
BALANCE = "what is held, owed or was paid at the document's date"
PRICE = "the price of one purchase, on its own date"
UNREAD = "nothing in the engine reads it"
STAYS = {
    "installment_plan.monthly_amount": CONTRACT, "installment_plan.final_payment": CONTRACT,
    "insurance_policy.face_amount": CONTRACT, "insurance_policy.premium_annual": CONTRACT,
    "amortization.payment_monthly": CONTRACT, "liability.limit": CONTRACT,
    "cash_back.amount": CONTRACT, "cash_back.min_house_amount": CONTRACT,
    "mortgage_tranche.min_amount": CONTRACT, "mortgage_tranche.min_house_floor": CONTRACT,
    "prepayment_privileges.original_principal": CONTRACT,
    "deposit_product.fund_amount": CONTRACT, "deposit_product.rate_eligible_cap": CONTRACT,
    "disability_coverage.monthly_cap": CONTRACT, "private_loan.principal": CONTRACT,
    "registered_contribution.amount": OWN_DATE,
    "registered_contribution.deduction_schedule.amount": OWN_DATE,
    "cash_flow.amount": OWN_DATE, "transaction_cost.amount": OWN_DATE,
    "refinance_option.cash_out": OWN_DATE,
    "refinance_option.advance_split.deductible_non_reg": OWN_DATE,
    "loan_prepayment.amount": OWN_DATE, "borrow_to_invest_option.amount": OWN_DATE,
    "credit_year.medical_expenses": OWN_DATE, "credit_year.donations": OWN_DATE,
    "credit_year.solidarity": OWN_DATE, "credit_year.union_dues": OWN_DATE,
    "credit_year.professional_dues": OWN_DATE,
    "property_purchase.closing_costs": OWN_DATE,
    "property_financing.mortgage_amount": OWN_DATE,
    "property_sale.selling_costs": OWN_DATE,
    "earnings_entry.employment_income": OWN_DATE,
    "zev_purchase.base_msrp": PRICE, "zev_purchase.trim_msrp": PRICE,
    "equity_grant.strike": PRICE,
    "account.balance": BALANCE, "account.acb": BALANCE, "liability.balance": BALANCE,
    "property.value": BALANCE, "property.acb": BALANCE,
    "cca_election.capital_cost": BALANCE, "cca_election.opening_ucc": BALANCE,
    "room.contribution_room": BALANCE, "rrsp_room.contribution_room": BALANCE,
    "rrsp_room.undeducted_contributions": BALANCE,
    "rrsp_room.undeducted_contributions.amount": BALANCE,
    "rrsp_room.undeducted_contributions.deduction_schedule.amount": OWN_DATE,
    "account.lsif.quebec_carryforward": BALANCE,
    "account.lsif.reference_year_taxable_income": BALANCE,
    "account.lsif.holding_amount": BALANCE,
    "account.resp.contributions_total": BALANCE, "account.resp.cesg_received": BALANCE,
    "account.resp.qesi_received": BALANCE, "account.resp.clb_received": BALANCE,
    "account.resp.beneficiary_history.contributions.amount": BALANCE,
    "account.resp.beneficiary_history.grants.cesg_received": BALANCE,
    "account.resp.beneficiary_history.grants.qesi_received": BALANCE,
    "account.resp.beneficiary_history.grants.clb_received": BALANCE,
    "liability.qc_carryforward_opening": BALANCE,
    "income.expenses_annual": UNREAD + " (#599)",
    "income_override.expenses_annual": "follows its pay once dated pay grows (#619)",
    "income.employer_rrsp_match.max": UNREAD,
    "contribution_limit_overrides.rrsp_annual_max": UNREAD + " (#603)",
    "contribution_limit_overrides.tfsa_annual_room": UNREAD + " (#603)",
}
# Plain numbers of the schema that are not dollars: rates, ages, counts and shares.
NOT_DOLLARS = {
    "account.expected_return", "account.mer", "account.management_fee",
    "account.interest_rate", "return_model.sigma", "return_model.reversion_speed",
    "return_model.volatility", "return_beliefs.equity_sigma",
    "return_beliefs.fixed_income_sigma", "emergency_reserve.target_months",
    "household_budget.discretionary_fraction", "zev_purchase.electric_range_km",
    "refinance_option.amortization_years", "disability_event.partial_return.salary_fraction",
    "deposit_rate_step.duration_days", "deposit_rate_step.duration_years",
    "amortization.years", "cash_back.term_years",
    "disability_coverage.replacement_rate", "property_funding_option.amortization_years",
    "property_financing.amortization_years", "property_carrying_costs.fraction_of_value",
    "property.appreciation_rate", "sensitivity_grid.values",
    "prepayment_privileges.payment_increase_multiplier",
    "prepayment_privileges.penalty_months_interest",
}


def _amounts(node, path=""):
    """(path, "money" or "number", description) for each amount or plain number."""
    if isinstance(node, list):
        for item in node:
            yield from _amounts(item, path)
        return
    if not isinstance(node, dict):
        return
    kind = ("money" if MONEY.search(str(node.get("$ref", ""))) else
            "number" if "number" in str(node.get("type", "")) else None)
    if kind:
        yield path, kind, node.get("description", "")
    for key, value in node.items():
        if key in ("description", "$comment", "x-uncertainty"):
            continue
        plain = key in ("properties", "items", "$defs", "anyOf", "oneOf", "allOf",
                        "then", "else", "if", "definitions")
        for found, its_kind, text in _amounts(value, path if plain else f"{path}.{key}"):
            yield found, its_kind, text or node.get("description", "")


def _of_the_schema():
    files = [ROOT / name for name in FILES] + sorted((ROOT / "schema/defs").glob("*.json"))
    found = {}
    for file in files:
        for path, kind, text in _amounts(json.loads(file.read_text())):
            name = path.lstrip(".")
            if name.split(".")[0] in ("money", "signed_money", "dated_amount", "rate",
                                      "percent0to1"):
                continue
            found.setdefault(name, (kind, []))[1].append(text)
    return found


def test_every_amount_of_the_schema_grows_or_stays_for_a_reason():
    ruled = GROWS_WITH_INFLATION | WHEN_INDEXED | FOLLOWS_PAY | set(STAYS)
    assert len(ruled) == (len(GROWS_WITH_INFLATION) + len(WHEN_INDEXED)
                          + len(FOLLOWS_PAY) + len(STAYS)), "a field is on two lists"
    found = _of_the_schema()
    unknown = set(found) - ruled - NOT_DOLLARS
    assert not unknown, f"say whether these grow with inflation: {sorted(unknown)}"
    assert not (ruled | NOT_DOLLARS) - set(found), "a listed field left the schema"
    assert not {name for name in NOT_DOLLARS if found[name][0] == "money"}


def test_the_schema_tells_the_reader_that_the_amount_grows():
    found = _of_the_schema()
    for name in GROWS_WITH_INFLATION | WHEN_INDEXED:
        assert any("grows with assumptions.inflation" in text
                   for text in found[name][1]), name
    for name in FOLLOWS_PAY:
        assert any("assumptions.salary_growth, not with inflation" in text
                   for text in found[name][1]), name


def test_a_new_amount_is_seen():
    schema = {"$defs": {"boat": {"properties": {
        "mooring": {"anyOf": [{"$ref": "#/$defs/money"}, {"type": "null"}]},
        "fuel": {"type": "number"}}}}}
    assert [(path, kind) for path, kind, _ in _amounts(schema)] == [
        (".boat.mooring", "money"), (".boat.fuel", "number")]
