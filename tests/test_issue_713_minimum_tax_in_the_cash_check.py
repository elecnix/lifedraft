"""Issue #713: the yearly cash check sees the minimum tax."""
import pytest

from output_plugins import _html_code
from rules_amt import minimum_tax_note
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_625_verdict_without_budget import _cottage, reports  # noqa: F401
from trajectory_invariants import check_cash_flow_solvency_identity

PRICE = 1_500_000


def _run(time_step='yearly', *, living_costs=80_000, **member):
    """One adult who sells investments with a large gain to buy a cottage in 2027.

    The minimum tax of that year comes back in part from 2028 on.
    """
    config = SimulationConfig(
        projection_years=3, start_year=2026, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=0, mortgage_balance=0, mortgage_rate=0.0, amortization_years=25,
        margin_available=0, children=[], living_costs=living_costs, province='quebec',
        time_step=time_step,
        portfolio_data={'accounts': {
            'non_reg': {'balance': 2_045_000, 'cost_basis': 60_000}}},
        family_members=[{'role': 'primary', 'id': 'a', 'gross_income': 100_000,
                         'birth_year': 1985, 'retirement_age': 65,
                         'cpp_monthly_estimated': 0, 'rrsp_balance': 0, **member}],
        properties=[{'id': 'cottage', 'kind': 'recreational', 'net_equity': PRICE,
                     'value_share': PRICE, 'secured_share': 0.0,
                     'purchase': {'year': 2027, 'closing_costs': 0.0}}])
    results = FamilySimulation(config).run()
    assert check_cash_flow_solvency_identity(results, {'start_year': 2026}) == []
    return results


def _refund(year):
    return year.amt_credit_recovered + year.qc_imr_credit_recovered


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_refund_pays_what_the_year_still_owes(time_step):
    year = _run(time_step)[2]
    # Living costs of 80,000 less 72,290 of pay leaves 7,710 to find, and the accounts
    # are empty. The refund is more than that, and only the rest is invested.
    assert year.solvency_shortfall == pytest.approx(7_710, abs=1)
    assert _refund(year) > 25_000
    assert year.solvency_covered == pytest.approx(year.solvency_shortfall)
    assert not year.ruined
    assert year.non_reg_balance == pytest.approx(_refund(year) - year.solvency_shortfall)


def test_a_refund_too_small_leaves_the_rest_unpaid():
    year = _run(living_costs=120_000)[2]
    assert year.solvency_covered == pytest.approx(_refund(year))
    assert year.ruined
    assert year.non_reg_balance == pytest.approx(0)


def test_the_note_names_the_tax_that_the_verdict_leaves_out():
    results = _run()
    assert not results[1].ruined and results[1].amt_unfunded == pytest.approx(83_900, abs=1)
    assert minimum_tax_note(results[:2], 2026) == (
        "The non-registered account couldn't pay all of the minimum tax: $83,900 is missing "
        "in 2027. The verdict on unpaid bills leaves this tax out.")


def test_the_note_names_the_sales_that_a_refund_does_not_undo():
    results = _run(tfsa_balance=300_000)
    # The TFSA pays the 7,710 of 2028 before the refund is known.
    assert results[2].total_tfsa == pytest.approx(300_000 - 7_710, abs=1)
    assert minimum_tax_note(results[2:], 2026) == (
        "A refund of minimum tax came in after savings or credit had paid the year's bills, "
        "in 2028. Those sales and loans stay as they are.")


def test_every_report_says_it_beside_the_verdict(reports):  # noqa: F811
    def sell_with_a_large_gain(doc):
        cottage = _cottage()
        cottage["value"]["amount"] = cottage["acb"] = PRICE
        doc["properties"].append(cottage)
        account = next(a for a in doc["accounts"] if a["kind"] == "non_reg")
        account["balance"]["amount"], account["acb"] = 1_520_000, 60_000
    rows, console, rendered = reports(change=sell_with_a_large_gain)
    note = rows[0]["solvency"]["minimum_tax"]
    assert "couldn't pay all of the minimum tax" in note
    for name, text in {"console": console, **rendered}.items():
        assert (_html_code(note) if name == "HtmlReport" else note) in text, name


def test_a_household_without_minimum_tax_gets_no_sentence(reports):  # noqa: F811
    rows, console, rendered = reports()
    assert all(row["solvency"]["minimum_tax"] is None for row in rows)
    for name, text in {"console": console, **rendered}.items():
        assert "minimum tax" not in text.lower(), name
