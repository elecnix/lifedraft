"""Issue #649: every dollar amount of the schema either grows or stays, for a reason.

The first list was made by reading, and it missed a field. This one is compared with the
schema itself: a new amount that is on neither list fails here until somebody says what
it means in a later year. The lists are then compared with the engine: in a document that
holds every amount said to grow, those amounts and no other must be converted.
"""
import copy
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.path.join(str(ROOT), "tests"))

import contract_schema
import input_contract
from dollars import amounts_of_the_year
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset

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
# A sweep's values take the rule of the field that they replace.
SWEPT = {"sensitivity_grid.values"}
FOLLOWS_PAY = {"income.amount", "income_override.amount"}

CONTRACT = "fixed by contract"
OWN_DATE = "one amount on its own date, in dollars of that date"
BALANCE = "what is held, owed or was paid at the document's date"
PRICE = "the price of one purchase, on its own date"
UNREAD = "nothing in the engine reads it"
REFUSED = "a document that declares one is refused"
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
    "credit_year.solidarity": OWN_DATE,
    "credit_year.union_dues": REFUSED, "credit_year.professional_dues": REFUSED,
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
# Amounts said to stay that the document of the last test can't hold, or holds for nothing.
NOT_IN_THE_DOCUMENT = {
    "credit_year.union_dues": REFUSED, "credit_year.professional_dues": REFUSED,
    "income.expenses_annual": UNREAD + " (#599)",
    "income_override.expenses_annual": UNREAD + " (#599)",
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
    "property.appreciation_rate",
    "prepayment_privileges.payment_increase_multiplier",
    "prepayment_privileges.penalty_months_interest",
}
# Whole numbers are years, ages, months and counts. A new one is looked at too.
WHOLE_NUMBERS = {
    "account.resp.beneficiary_history.contributions.year",
    "account.resp.beneficiary_history.grants.year", "assumptions.resp.study_duration_years",
    "assumptions.resp.study_start_age", "benefit_claim.oas.defer_months",
    "benefit_entitlement.cpp.claim_age", "benefit_entitlement.oas.claim_age",
    "credit_year.year", "disability_coverage.waiting_period_days",
    "disability_event.duration_months", "disability_event.partial_return.months",
    "disability_event.start_age", "earnings_entry.year", "emergency_reserve.replenish_priority",
    "employment_contract.non_compete.months", "employment_contract.notice_days",
    "equity_grant.shares", "expense_segment.active_months", "first_home_purchase.year",
    "horizon.until_age", "installment_plan.number_of_payments", "locked_until.age",
    "mortality_belief.assumed_death_age", "property_purchase.year", "property_sale.year",
    "real_base_year", "refinance_option.deployment_lag_months",
    "refinance_option.deployment_schedule_years",
    "registered_contribution.deduction_schedule.year", "renewal_option.term_years",
    "retirement_age_candidates.candidate_ages", "return_model.crash_year",
    "return_model.n_years", "return_model.recovery_years", "return_model.seed",
    "rrsp_room.undeducted_contributions.deduction_schedule.year",
    "transaction_cost_installments.months", "zev_purchase.lease_term_months",
}


def _amounts(node, path=""):
    """(path, "money", "number" or "whole", description) for each amount or number."""
    if isinstance(node, list):
        for item in node:
            yield from _amounts(item, path)
        return
    if not isinstance(node, dict):
        return
    kind = ("money" if MONEY.search(str(node.get("$ref", ""))) else
            "number" if "number" in str(node.get("type", "")) else
            "whole" if "integer" in str(node.get("type", "")) else None)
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
    """{path: (its kinds, its descriptions)}, from every file of the schema."""
    files = [file for file in sorted((ROOT / "schema").rglob("*.json"))
             if file.name != "example.json"]
    found = {}
    for file in files:
        for path, kind, text in _amounts(json.loads(file.read_text())):
            name = path.lstrip(".")
            if name.split(".")[0] in ("money", "signed_money", "dated_amount", "rate",
                                      "percent0to1"):
                continue
            kinds, texts = found.setdefault(name, (set(), []))
            kinds.add(kind)
            texts.append(text)
    return found


def test_every_amount_of_the_schema_grows_or_stays_for_a_reason():
    ruled = GROWS_WITH_INFLATION | WHEN_INDEXED | FOLLOWS_PAY | set(STAYS)
    assert len(ruled) == (len(GROWS_WITH_INFLATION) + len(WHEN_INDEXED)
                          + len(FOLLOWS_PAY) + len(STAYS)), "a field is on two lists"
    found = _of_the_schema()
    others = NOT_DOLLARS | WHOLE_NUMBERS | SWEPT
    unknown = set(found) - ruled - others
    assert not unknown, f"say whether these grow with inflation: {sorted(unknown)}"
    assert not (ruled | others) - set(found), "a listed field left the schema"
    assert not {name for name in others if "money" in found[name][0]}


def test_the_schema_tells_the_reader_that_the_amount_grows():
    found = _of_the_schema()
    def saying(words):
        return {name for name, (_, texts) in found.items() if any(words in text for text in texts)}
    assert saying("grows with assumptions.inflation") == GROWS_WITH_INFLATION | WHEN_INDEXED
    assert saying("assumptions.salary_growth, not with inflation") == FOLLOWS_PAY


def test_a_new_amount_is_seen():
    schema = {"$defs": {"boat": {"properties": {
        "mooring": {"anyOf": [{"$ref": "#/$defs/money"}, {"type": "null"}]},
        "fuel": {"type": "number"}, "crew": {"type": ["integer", "null"]}}}}}
    assert [(path, kind) for path, kind, _ in _amounts(schema)] == [
        (".boat.mooring", "money"), (".boat.fuel", "number"),
        (".boat.crew", "whole")]


def _document_with_every_growing_amount():
    """The shipped example's couple and children, with an amount of its own in each field
    that is said to grow. Returns the document and {field of the schema: amount}."""
    doc = _two_generation_subset(_load_example())
    doc["dollars"] = "nominal"
    doc["assumptions"]["inflation"] = 0.02
    marks = {}

    def mark(field):
        marks[field] = 1_009.0 + 10 * len(marks)
        return marks[field]
    people = {person["id"]: person for person in doc["people"]}
    today = doc["as_of"]
    people["p1"]["benefits"] = {
        "cpp": {"monthly_amount": mark("benefit_claim.cpp.monthly_amount"),
                "start_date": "2045-04-01", "as_of": today},
        "employer_pension": {"start_date": "2045-04-01", "indexed": True, "annual_amount":
                             mark("benefit_claim.employer_pension.annual_amount")}}
    people["p2"]["entitlements"] = {"cpp": {
        "claim_age": 65, "as_of": today, "estimated_monthly_at_65":
        mark("benefit_entitlement.cpp.estimated_monthly_at_65")}}
    people["ca"]["study_periods"] = [{
        "institution": "College", "program": "Any", "start_date": "2030-09-01",
        "end_date": "2030-12-20", "tuition": mark("study_period.tuition")}]
    doc["gifts"][0]["amount"] = mark("gift.amount")
    doc["household_budget"]["annual_living_costs"] = mark("household_budget.annual_living_costs")
    doc["household_budget"]["expense_segments"][0]["amount"] = mark("expense_segment.amount")
    beliefs = doc["assumptions"]
    beliefs["retirement"]["spending_target"] = mark("retirement_beliefs.spending_target")
    beliefs["tax_law_overrides"]["oas"]["annual_max_override"] = mark(
        "tax_law_overrides.oas.annual_max_override")
    for strategy in doc["decisions"]["contribution_strategy"]:
        if strategy["deduct_later"]:
            strategy["deduct_later_bracket_target"] = mark(
                "contribution_strategy.deduct_later_bracket_target")
    doc["properties"].append({
        "id": "flat", "kind": "rental", "acb": 300_000,
        "owner": {"joint": [{"person": "p1", "pct": 0.5}, {"person": "p2", "pct": 0.5}]},
        "value": {"amount": 300_000, "as_of": today},
        "designated_principal_residence_years": [],
        "carrying_costs": {
            "annual_amount": mark("property_carrying_costs.annual_amount")},
        "rental": {"as_of": today,
                   "gross_rent_annual": mark("rental_facts.gross_rent_annual"),
                   "expenses_annual": mark("rental_facts.expenses_annual")}})
    return doc, marks


def _with_the_other_amounts(doc):
    """``doc`` with the blocks of the schema that hold an amount said to stay, and that
    the example leaves out. The amounts are any; none of them may move."""
    people = {person["id"]: person for person in doc["people"]}
    accounts = {account["id"]: account for account in doc["accounts"]}
    debts = {debt["kind"]: debt for debt in doc["liabilities"]}
    homes = {place["id"]: place for place in doc["properties"]}
    pay = people["p1"]["incomes"][0]
    pay["disability_coverage"] = {
        "waiting_period_days": 119, "monthly_cap": 6_001, "replacement_rate": 0.6,
        "taxable": False, "premium_payer": "employee"}
    people["p1"]["credits"] = [{"year": 2031, "medical_expenses": 4_001,
                                "donations": 1_501, "solidarity": 301}]
    people["p1"]["earnings_history"] = [{"year": 2020, "employment_income": 58_001}]
    people["p1"]["room"]["rrsp"]["undeducted_contributions"] = 2_001
    people["p2"]["room"]["rrsp"]["undeducted_contributions"] = {
        "amount": 3_001, "contributed_on": "2025-06-01",
        "deduction_schedule": [{"year": 2027, "amount": 3_001}]}
    funds = [a for a in doc["accounts"] if a["kind"] == "lsif"][0]["lsif"]
    funds.update(holding_amount=5_001, reference_year_taxable_income=90_001)
    debts["mortgage"]["cash_back"] = {
        "amount": 2_501, "clawback_rate": 1.0, "term_years": 5, "min_house_amount": 100_001}
    debts["heloc"]["qc_carryforward_opening"] = 701
    flat = homes["flat"]
    flat["rental"]["cca"] = {"rate": 0.04, "capital_cost": 200_001, "opening_ucc": 180_001}
    flat["sale"] = {"year": 2050, "selling_costs": 9_001}
    doc["properties"].append({
        **{k: v for k, v in flat.items() if k not in ("rental", "carrying_costs", "sale")},
        "id": "cottage", "kind": "recreational",
        "purchase": {"year": 2031, "closing_costs": 7_001, "financing": {
            "mortgage_amount": 150_001, "rate": 0.05, "rate_type": "fixed",
            "amortization_years": 20}}})
    doc["registered_contributions"] = [{
        "id": "dated", "contributor": "p1", "account": "p1_rrsp", "date": "2027-02-01",
        "amount": 1_901, "source": "external", "deduction_timing": "scheduled",
        "deduction_schedule": [{"year": 2028, "amount": 1_901}]}]
    doc["installments"] = [{
        "id": "phone", "owner": "p1", "description": "phone", "start_date": "2026-08-01",
        "monthly_amount": 41, "number_of_payments": 24, "final_payment": 39, "rate": 0.0,
        "non_discretionary": True}]
    doc["zev_purchases"] = [{
        "id": "car", "acquisition_date": "2027-05-01", "base_msrp": 45_001,
        "trim_msrp": 48_001, "vehicle_class": "car", "propulsion": "battery_electric",
        "is_lease": False}]
    doc["equity_grants"] = [{
        "id": "options", "owner": "p1", "grantor": "The employer", "grant_date": "2026-01-01",
        "vesting": {"cliff_date": "2027-01-01", "fully_vested_date": "2030-01-01"},
        "strike": 3, "liquidity": "private"}]
    decisions = doc["decisions"]
    decisions["loan_prepayments"] = [{
        "id": "extra", "target": debts["mortgage"]["id"], "amount": 4_501,
        "on": "2027-06-01", "source": "savings"}]
    decisions["borrow_to_invest"] = [{
        "id": "borrow", "label": "Borrow", "source": debts["heloc"]["id"], "amount": 20_001,
        "target_account": "non_reg"}]
    decisions["deposit_products"] = [{
        "id": "deposit", "label": "Deposit", "account_kind": "non_reg", "fund_amount": 10_001,
        "rate_eligible_cap": 50_001, "funding_source": "non_reg", "tax_character": "interest",
        "rate_schedule": [{"rate": 0.03}]}]
    decisions["mortgage"]["structure_options"].append({
        "id": "three_parts", "label": "Three parts", "tranches": [
            {"kind": "house", "min_amount": 300_001, "min_house_floor": 250_001},
            {"kind": "investment", "deductible": True},
            {"kind": "line", "rate": 0.05, "rate_type": "variable"}]})
    return doc


def _held(schema, node, value, name=""):
    """The amounts of the schema that a document fills in."""
    reference = str(node.get("$ref", ""))
    if value is None:
        return
    if MONEY.search(reference) or name in STAYS and not isinstance(value, (dict, list)):
        yield name
        return
    if reference:
        block = reference.rsplit("/", 1)[1]
        yield from _held(schema, schema["$defs"][block], value, block)
    for key in ("anyOf", "oneOf", "allOf"):
        for branch in node.get(key, []):
            yield from _held(schema, branch, value, name)
    if isinstance(value, dict):
        for key in set(node.get("properties", {})) & set(value):
            yield from _held(schema, node["properties"][key], value[key],
                             f"{name}.{key}".lstrip("."))
    for item in value if isinstance(value, list) else []:
        yield from _held(schema, node.get("items", {}), item, name)


def _numbers(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _numbers(value, path + (key,))
    elif isinstance(node, (list, tuple)):
        for i, value in enumerate(node):
            yield from _numbers(value, path + (i,))
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node


@pytest.mark.parametrize("basis", ["nominal", "real"])
def test_the_engine_converts_the_amounts_said_to_grow_and_no_other(basis):
    """A field moved between the amounts that grow and those that stay fails here: this
    compares the lists with what the start of a year does to a whole household in 40 years,
    when everybody has long been retired. It doesn't check why an amount stays."""
    doc, marks = _document_with_every_growing_amount()
    assert set(marks) == GROWS_WITH_INFLATION | WHEN_INDEXED
    _with_the_other_amounts(doc)
    schema = contract_schema.compose_schema()
    contract_schema.validate_contract(doc)
    assert set(STAYS) - set(_held(schema, schema, doc)) == set(NOT_IN_THE_DOCUMENT)
    if basis == "real":
        doc.update(dollars="real", real_base_year=int(doc["as_of"][:4]))
    config = SimulationConfig.from_dict(input_contract.to_internal_config(copy.deepcopy(doc)))
    before = dict(_numbers(vars(amounts_of_the_year(config, 0))))
    after = dict(_numbers(vars(amounts_of_the_year(config, 40))))
    assert before.keys() == after.keys()
    for field, amount in marks.items():
        assert amount in before.values(), f"{field} doesn't reach the engine"
    moved = {path: after[path] / before[path] for path in before
             if after[path] != before[path]}
    if basis == "real":
        assert not moved
        return
    assert set(moved) == {path for path in before if before[path] in marks.values()}
    pension = marks["benefit_claim.employer_pension.annual_amount"]
    for path, growth in moved.items():
        if before[path] == pension:  # rises from its first payment only
            assert 1 < growth < 1.02 ** 40, path
        else:
            assert growth == pytest.approx(1.02 ** 40), path
