"""#350: the Quebec abatement is a share of BASIC federal tax, after the credits.

Source: Canada Revenue Agency, 2023 income tax return for residents of Quebec, 5005-R E (23),
https://www.canada.ca/content/dam/cra-arc/formspubs/pbg/5005-r/5005-r-23e.pdf
Line 42900 is the tax on taxable income (line 76) less the credits (line 35000), and
line 44000 is line 42900 x 16.5%.
"""
import pytest

from countries.canada import tax_calc
from countries.canada.tax_calc import (
    compute_total_tax, quebec_abatement_on_credits, regular_federal_tax,
)


def _official_2023_return(pay):
    """The form's lines for an employee with no other income or credit. The form prints both
    amounts and the brackets. Up to 106,717, only the first two brackets apply."""
    line_76 = 0.15 * min(pay, 53_359) + 0.205 * max(0, pay - 53_359)
    line_35000 = 0.15 * (15_000 + 1_368)  # basic personal and Canada employment amounts
    line_42900 = max(0, line_76 - line_35000)
    line_44000 = 0.165 * line_42900
    return line_42900 - line_44000


def _federal_tax(pay, province="quebec", year=2023):
    return compute_total_tax(pay, employment_income=pay, year=year,
                             province=province)["breakdown"]


@pytest.mark.parametrize("pay, tax", [
    (21_000, 580.16),      # 3,150.00 - 2,455.20 = 694.80, less 114.64
    (60_000, 5_769.90),    # 9,365.26 - 2,455.20 = 6,910.06, less 1,140.16
    (100_000, 12_616.90),  # 17,565.26 - 2,455.20 = 15,110.06, less 2,493.16
])
def test_a_quebec_employee_pays_what_the_official_return_says(pay, tax):
    assert _official_2023_return(pay) == pytest.approx(tax, abs=0.01)
    assert _federal_tax(pay)["federal_after_credits"] == pytest.approx(tax, abs=0.01)


def test_the_breakdown_shows_each_line():
    lines = _federal_tax(60_000)
    assert lines["federal_before_abatement"] == pytest.approx(9_365.26, abs=0.01)
    assert lines["credits_total"] == pytest.approx(2_455.20, abs=0.01)
    assert lines["federal_basic_tax"] == pytest.approx(6_910.06, abs=0.01)
    assert lines["quebec_abatement"] == pytest.approx(1_140.16, abs=0.01)


def test_credits_above_the_tax_leave_nothing_to_abate():
    lines = _federal_tax(16_000)  # 2,400.00 of tax, 2,455.20 of credits
    assert lines["federal_basic_tax"] == lines["quebec_abatement"] == 0
    assert lines["federal_after_credits"] == 0


@pytest.mark.parametrize("province, saved", [("quebec", 125.25), ("ontario", 150.00)])
def test_a_credit_of_150_lowers_the_tax_by_its_share(province, saved):
    def tax(credits):
        return 10_000 - credits - quebec_abatement_on_credits(
            10_000, credits, year=2023, province=province)
    assert tax(0) - tax(150) == pytest.approx(saved, abs=0.01)


def test_another_province_has_no_abatement():
    lines = _federal_tax(60_000, province="ontario", year=2026)
    assert lines["quebec_abatement"] == 0
    # 8,496.01 of tax on the 2026 brackets, less 14% x (16,452 + 1,501).
    assert lines["federal_after_credits"] == pytest.approx(5_982.59, abs=0.01)


def test_the_minimum_tax_is_compared_with_the_same_regular_tax(monkeypatch):
    """The rule compares the minimum with the tax of the return, for the year's income."""
    from countries.canada import amt
    from test_issue_710_wire_amt import _run_year
    seen = []
    compare = amt.total_tax_with_amt

    def spy(**arguments):
        seen.append(arguments)
        return compare(**arguments)
    monkeypatch.setattr(amt, "total_tax_with_amt", spy)
    _run_year(non_reg_balance=2_000_000, non_reg_acb=200_000, net_target=600_000)
    arguments = max(seen, key=lambda a: a["regular_tax"])
    assert arguments["regular_tax"] > 0
    expected = regular_federal_tax(arguments["taxable_income"], 0.0, 2026, "quebec")
    assert arguments["regular_tax"] == pytest.approx(expected["after_credits"])


def test_a_year_without_quebec_data_uses_the_known_rate():
    class NoRecord:
        def _load_year(self, *_):
            raise ValueError("no record")
    assert quebec_abatement_on_credits(
        10_000, 0, year=2026, provider=NoRecord()) == 10_000 * tax_calc.QC_ABATEMENT
