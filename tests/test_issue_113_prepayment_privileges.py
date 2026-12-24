"""Issue #113: closed-mortgage prepayment privileges reach the real fold.

All figures are fabricated and round (DP#4/DP#15). The integration tests enter
through the JSON contract and drive ``FamilySimulation.run()``; they never build
engine state or reimplement the penalty formula (DP#11/DP#18).
"""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import countries.canada  # noqa: F401 -- register the jurisdiction

import contract_errors
import contract_schema
import input_contract as ic
from _example_doc import minimal_example
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START_YEAR = 2026
PREPAY_YEAR = 2028


def _doc(amount, *, privileges=None, prepayments=None, original_principal=100_000):
    doc = minimal_example()
    mortgage = next(l for l in doc["liabilities"] if l["kind"] == "mortgage")
    block = {
        "original_principal": original_principal,
        "annual_lump_sum_pct": 0.10,
        "payment_increase_multiplier": 0.0,
        "penalty_mode": "three_months_interest",
        "penalty_months_interest": 3,
        "penalty_rate_basis": "contract",
    }
    block.update(privileges or {})
    if block["penalty_mode"] == "ird":
        for key in ("penalty_months_interest", "penalty_rate_basis",
                    "standard_variable_rate"):
            block.pop(key, None)
    mortgage.update({
        "balance": {"amount": 100_000, "as_of": doc["as_of"]},
        "rate": 0.06,
        "rate_type": "fixed",
        "open": False,
        "renewal_date": "2031-03-01",
        "amortization": {"years": 25, "payment_monthly": 644},
        "prepayment_privileges": block,
    })
    if prepayments is None:
        prepayments = [{
            "id": "extra_principal",
            "target": mortgage["id"],
            "amount": amount,
            "on": f"{PREPAY_YEAR}-03-01",
            "source": "savings",
        }]
    doc["decisions"]["loan_prepayments"] = prepayments
    return doc


def _run(doc):
    logging.disable(logging.WARNING)
    try:
        cfg = SimulationConfig.from_dict(ic.to_internal_config(doc))
        return FamilySimulation(cfg).run()
    finally:
        logging.disable(logging.NOTSET)


def _at(results, year):
    return results[year - START_YEAR]


def test_excess_costs_more_than_the_same_loans_within_privilege_prepayment():
    """$8k is free inside a 10% privilege; $15k pays 3 months on the $5k excess."""
    baseline = _run(_doc(0))
    within = _run(_doc(8_000))
    beyond = _run(_doc(15_000))

    within_year = _at(within, PREPAY_YEAR)
    beyond_year = _at(beyond, PREPAY_YEAR)
    baseline_year = _at(baseline, PREPAY_YEAR)

    assert within_year.loan_prepayment_penalty == 0.0
    assert beyond_year.loan_prepayment_penalty == pytest.approx(75.0)
    assert (beyond_year.loan_prepayment + beyond_year.loan_prepayment_penalty
            > within_year.loan_prepayment + within_year.loan_prepayment_penalty)

    # The penalty is a cash cost on top of principal, not a reporting-only label.
    assert (baseline_year.contributions_total - within_year.contributions_total
            == pytest.approx(8_000, abs=0.01))
    assert (baseline_year.contributions_total - beyond_year.contributions_total
            == pytest.approx(15_075, abs=0.01))


def test_ird_prices_the_excess_over_the_remaining_term():
    """IRD on the $5k excess: 5,000 x (6% - 4%) x 36/12 = $300."""
    baseline = _run(_doc(0))
    beyond = _run(_doc(15_000, privileges={
        "penalty_mode": "ird", "ird_comparison_rate": 0.04,
    }))
    year = _at(beyond, PREPAY_YEAR)
    assert year.loan_prepayment_penalty == pytest.approx(300.0)
    assert (baseline_year_contributions := _at(
        baseline, PREPAY_YEAR).contributions_total) - year.contributions_total == pytest.approx(
            15_300, abs=0.01)


def test_standard_variable_basis_prices_the_penalty_at_the_declared_rate():
    """5,000 x 7% x 3/12 = $87.50, not 6% of the discounted contract rate."""
    beyond = _run(_doc(15_000, privileges={
        "penalty_rate_basis": "standard_variable",
        "standard_variable_rate": 0.07,
    }))
    assert _at(beyond, PREPAY_YEAR).loan_prepayment_penalty == pytest.approx(87.5)


def test_the_declared_number_of_penalty_months_reaches_the_arithmetic():
    """A six-month clause charges twice the three-month amount: $150, not $75."""
    beyond = _run(_doc(15_000, privileges={"penalty_months_interest": 6}))
    assert _at(beyond, PREPAY_YEAR).loan_prepayment_penalty == pytest.approx(150.0)


def test_the_annual_allowance_resets_at_each_calendar_year():
    """Two $10k lumps in two years are each inside a fresh 10% allowance."""
    prepayments = [
        {"id": "year_one", "target": "mortgage_main", "amount": 10_000,
         "on": "2028-03-01", "source": "savings"},
        {"id": "year_two", "target": "mortgage_main", "amount": 10_000,
         "on": "2029-03-01", "source": "savings"},
    ]
    result = _run(_doc(0, prepayments=prepayments))
    assert _at(result, 2028).loan_prepayment_penalty == 0.0
    assert _at(result, 2029).loan_prepayment_penalty == 0.0


def test_two_prepayments_in_one_year_share_the_annual_allowance():
    """The second $7k uses only the $2k left, so its $5k excess pays the penalty."""
    baseline = _run(_doc(0))
    prepayments = [
        {"id": "first", "target": "mortgage_main", "amount": 8_000,
         "on": "2028-03-01", "source": "savings"},
        {"id": "second", "target": "mortgage_main", "amount": 7_000,
         "on": "2028-09-01", "source": "savings"},
    ]
    result = _run(_doc(0, prepayments=prepayments))
    year = _at(result, PREPAY_YEAR)
    assert year.loan_prepayment == pytest.approx(15_000)
    assert year.loan_prepayment_penalty == pytest.approx(75.0)
    assert (_at(baseline, PREPAY_YEAR).contributions_total - year.contributions_total
            == pytest.approx(15_075, abs=0.01))


def test_the_penalty_is_debited_from_the_source_funding_that_prepayment():
    """A non-registered $8k stays free; the savings-funded $7k pays its own $75."""
    baseline = _run(_doc(0))
    prepayments = [
        {"id": "from_sale", "target": "mortgage_main", "amount": 8_000,
         "on": "2028-03-01", "source": "non_reg"},
        {"id": "from_savings", "target": "mortgage_main", "amount": 7_000,
         "on": "2028-09-01", "source": "savings"},
    ]
    result = _run(_doc(0, prepayments=prepayments))
    year = _at(result, PREPAY_YEAR)
    assert year.loan_prepayment_penalty == pytest.approx(75.0)
    assert (_at(baseline, PREPAY_YEAR).contributions_total - year.contributions_total
            == pytest.approx(7_075, abs=0.01))
    # The sale funds principal 8,000 plus its own tax (its penalty is zero).
    assert year.loan_prepayment_tax > 0


def test_the_allowance_is_a_percentage_of_original_not_current_principal():
    """A 10% privilege on $200k original lets a $15k repayment pass free."""
    result = _run(_doc(15_000, original_principal=200_000))
    year = _at(result, PREPAY_YEAR)
    assert year.loan_prepayment_penalty == 0.0
    assert year.loan_prepayment == pytest.approx(15_000)


def test_a_full_repayment_gets_no_privilege():
    """The closing lump pays three months' interest on the WHOLE balance."""
    from countries.canada.prepayment_privileges import PrepaymentPrivileges
    from countries.canada.rate_model import amortization_schedule, build_rate_path

    path = build_rate_path("fixed", 0.06, 25, "fixed", [0.06])
    plain = amortization_schedule(100_000, path, 25, 1)
    closing_balance = plain[0]["balance"]
    terms = PrepaymentPrivileges(
        original_principal=100_000, annual_lump_sum_pct=0.10,
        payment_increase_multiplier=0.0,
        penalty_mode="three_months_interest",
        penalty_months_interest=3, penalty_rate_basis="contract",
        contract_rate=0.06, remaining_term_months=300)
    closed = amortization_schedule(
        100_000, path, 25, 1,
        lump_sums={0: [{"id": "close", "amount": closing_balance,
                       "on": "2026-01-31"}]},
        prepayment_privileges=terms)
    assert closed[-1]["balance"] == 0.0
    assert closed[-1]["prepayment_free"] == 0.0
    assert closed[-1]["prepayment_penalties"]["close"] == pytest.approx(
        closing_balance * 0.06 * 3 / 12)
    from simulation import _mortgage_data_for
    fallback = _mortgage_data_for(0, amort_annual=[], amort=closed)
    assert fallback["prepayment_penalties"]["close"] == pytest.approx(
        closing_balance * 0.06 * 3 / 12)


def test_the_terms_mapper_returns_none_without_a_mortgage():
    from contract_liabilities import map_mortgage_prepayment_privileges
    assert map_mortgage_prepayment_privileges(None) is None


def test_the_payment_increase_privilege_is_per_payment_and_separate():
    from countries.canada.prepayment_privileges import (
        PrepaymentPrivileges, split_prepayment)
    terms = PrepaymentPrivileges(
        original_principal=100_000, annual_lump_sum_pct=0.10,
        payment_increase_multiplier=1.0,
        penalty_mode="three_months_interest",
        penalty_months_interest=3, penalty_rate_basis="contract",
        contract_rate=0.06, remaining_term_months=300)
    # A monthly increase uses the per-payment room, not the annual allowance.
    split = split_prepayment(
        terms, 500, regular_payment=644, lump_sum_used_ytd=0,
        use_lump_sum_allowance=False)
    assert split == {"lump_sum": 0.0, "payment_increase": 500.0,
                     "excess": 0.0}
    # Beyond that per-payment room it is penalized; the annual allowance is
    # still untouched for a dated lump sum later in the year.
    split = split_prepayment(
        terms, 1_000, regular_payment=644, lump_sum_used_ytd=0,
        use_lump_sum_allowance=False)
    assert split == {"lump_sum": 0.0, "payment_increase": 644.0,
                     "excess": 356.0}


def test_the_schema_requires_the_rate_the_chosen_penalty_mode_uses():
    missing_standard = _doc(15_000, privileges={
        "penalty_rate_basis": "standard_variable"})
    with pytest.raises(contract_errors.ContractValidationError,
                       match="standard_variable_rate"):
        contract_schema.validate_contract(missing_standard)

    unused_three_month_fields = _doc(15_000, privileges={
        "penalty_mode": "ird", "ird_comparison_rate": 0.05,
    })
    mortgage = next(l for l in unused_three_month_fields["liabilities"]
                    if l["kind"] == "mortgage")
    mortgage["prepayment_privileges"].update({
        "penalty_months_interest": 3, "penalty_rate_basis": "contract"})
    with pytest.raises(contract_errors.ContractValidationError,
                       match="penalty_months_interest"):
        contract_schema.validate_contract(unused_three_month_fields)


def _terms(**overrides):
    from countries.canada.prepayment_privileges import PrepaymentPrivileges
    base = dict(
        original_principal=100_000, annual_lump_sum_pct=0.10,
        payment_increase_multiplier=0.0,
        penalty_mode="three_months_interest",
        penalty_months_interest=3, penalty_rate_basis="contract",
        contract_rate=0.06, remaining_term_months=36)
    if overrides.get("penalty_mode") == "ird":
        for key in ("penalty_months_interest", "penalty_rate_basis",
                    "standard_variable_rate"):
            if key not in overrides:
                base[key] = None
    base.update(overrides)
    return PrepaymentPrivileges(**base)


@pytest.mark.parametrize("overrides, message", [
    ({"original_principal": 0}, "original_principal"),
    ({"annual_lump_sum_pct": 1.1}, "annual_lump_sum_pct"),
    ({"payment_increase_multiplier": -1}, "payment_increase_multiplier"),
    ({"remaining_term_months": -1}, "remaining_term_months"),
    ({"contract_rate": 6.0}, "contract_rate"),
    ({"penalty_mode": "bogus"}, "penalty_mode"),
    ({"penalty_months_interest": None}, "penalty_months_interest"),
    ({"penalty_rate_basis": "bogus"}, "penalty_rate_basis"),
    ({"penalty_rate_basis": "standard_variable"}, "standard_variable_rate"),
    ({"penalty_rate_basis": "standard_variable",
      "standard_variable_rate": 1.1}, "standard_variable_rate"),
    ({"standard_variable_rate": 0.07}, "only valid"),
    ({"ird_comparison_rate": 0.04}, "only valid"),
    ({"penalty_mode": "ird"}, "ird_comparison_rate"),
    ({"penalty_mode": "ird", "ird_comparison_rate": 1.1},
     "ird_comparison_rate"),
    ({"penalty_mode": "ird", "ird_comparison_rate": 0.04,
      "penalty_months_interest": 3}, "not valid"),
])
def test_terms_refuse_missing_or_contradictory_data(overrides, message):
    with pytest.raises(ValueError, match=message):
        _terms(**overrides)


def test_pure_pricing_refuses_negative_amounts_and_zero_excess_is_free():
    from countries.canada.prepayment_privileges import (
        excess_penalty, price_prepayment, split_prepayment)
    terms = _terms()
    with pytest.raises(ValueError, match="negative"):
        split_prepayment(terms, -1, regular_payment=0, lump_sum_used_ytd=0)
    with pytest.raises(ValueError, match="negative"):
        price_prepayment(terms, -1, regular_payment=0,
                         lump_sum_used_ytd=0, remaining_months=36)
    assert price_prepayment(terms, 0, regular_payment=0,
                            lump_sum_used_ytd=0, remaining_months=36)["penalty"] == 0
    assert excess_penalty(terms, 0, 36) == 0.0
    # Rates rose above the contract rate: the IRD is a real zero.
    assert excess_penalty(_terms(penalty_mode="ird", ird_comparison_rate=0.07),
                          5_000, 36) == 0.0


def test_a_monthly_extra_over_its_increase_room_pays_each_month():
    from countries.canada.rate_model import (
        amortization_schedule, annual_summary, build_rate_path)
    from simulation import _mortgage_data_for

    path = build_rate_path("fixed", 0.06, 25, "fixed", [0.06])
    schedule = amortization_schedule(
        100_000, path, 25, 12, extra_payment=1_000,
        prepayment_privileges=_terms())
    assert schedule[0]["extra_payment"] == pytest.approx(1_000)
    # No payment-increase privilege is declared, so each of the twelve monthly
    # extras is excess ($1,000 x 6% x 3/12 = $15), and the annual allowance is
    # NOT consumed by the monthly mechanism.
    assert all(e["extra_payment_penalty"] == pytest.approx(15.0)
               for e in schedule)
    assert sum(e["extra_payment_penalty"] for e in schedule
               ) == pytest.approx(180.0)
    summary = annual_summary(schedule)[0]
    assert summary["extra_payment_penalty"] == pytest.approx(180.0)
    assert summary["total_payment"] == pytest.approx(
        sum(e["payment"] + e["extra_payment"] + e["extra_payment_penalty"]
            for e in schedule))
    fallback = _mortgage_data_for(0, amort_annual=[], amort=schedule)
    assert fallback["total_payment"] == pytest.approx(summary["total_payment"])
    assert fallback["prepayment_penalties"] == summary["prepayment_penalties"]


def test_a_negative_monthly_extra_and_a_negative_lump_are_refused():
    from countries.canada.rate_model import amortization_schedule, build_rate_path
    path = build_rate_path("fixed", 0.06, 25, "fixed", [0.06])
    with pytest.raises(ValueError, match="negative"):
        amortization_schedule(
            100_000, path, 25, 1,
            lump_sums={0: [{"id": "bad", "amount": -1, "on": "2026-01-31"}]})


def test_the_fold_refuses_a_mortgage_prepayment_with_no_priced_penalty():
    from types import SimpleNamespace
    from rules_debt import apply_loan_prepayment

    cfg = SimulationConfig.from_dict(ic.to_internal_config(_doc(8_000)))
    ws = SimpleNamespace(mort={"prepayment_penalties": {}},
                         mortgage_prepayment=8_000,
                         opening_mortgage_balance=100_000)
    ctx = SimpleNamespace(config=cfg, calendar_year=PREPAY_YEAR)
    with pytest.raises(ValueError, match="no priced mortgage penalty"):
        apply_loan_prepayment(ws, ctx)


def test_an_open_term_cannot_also_declare_a_prepayment_privilege():
    doc = _doc(8_000)
    next(l for l in doc["liabilities"] if l["kind"] == "mortgage")["open"] = True
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match="open=true"):
        ic.to_internal_config(doc)


def test_a_multi_tranche_facility_without_privileges_still_loads():
    import copy

    doc = _doc(0, prepayments=[])
    mortgage = next(l for l in doc["liabilities"] if l["kind"] == "mortgage")
    mortgage.pop("prepayment_privileges")
    second = copy.deepcopy(mortgage)
    second["id"] = "mortgage_second"
    second["balance"] = {"amount": 20_000, "as_of": mortgage["balance"]["as_of"]}
    doc["liabilities"].append(second)
    legacy = ic.to_internal_config(doc)
    assert legacy["property"]["mortgage_balance"] == 120_000
    assert "prepayment_privileges" not in legacy["property"]


def test_multi_tranche_privileges_are_refused_loudly():
    import copy

    doc = _doc(0, prepayments=[])
    mortgage = next(l for l in doc["liabilities"] if l["kind"] == "mortgage")
    second = copy.deepcopy(mortgage)
    second["id"] = "mortgage_second"
    second["balance"] = {"amount": 20_000, "as_of": mortgage["balance"]["as_of"]}
    doc["liabilities"].append(second)
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match="per-tranche"):
        ic.to_internal_config(doc)
