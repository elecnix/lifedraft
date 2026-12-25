"""Issue #792: Quebec's dividend tax credit, from Revenu Quebec's guide TP-1.G,
line 415 (2023, 2024 and 2025). The credit is 16.1460% of an eligible dividend
received and 3.9330% of any other. The 2026 guide isn't out yet.
"""

import pytest

from countries.canada.income_type import IncomeType, effective_tax_rate

# The federal credit, on the taxable dividend.
FEDERAL = {IncomeType.ELIGIBLE_DIVIDEND: 0.150198, IncomeType.NON_ELIGIBLE_DIVIDEND: 0.090301}


@pytest.mark.parametrize('year', [2023, 2024, 2025, 2026])
@pytest.mark.parametrize('kind, taxable, credit', [
    (IncomeType.ELIGIBLE_DIVIDEND, 1.38, 0.161460),
    (IncomeType.NON_ELIGIBLE_DIVIDEND, 1.15, 0.039330),
])
def test_the_credit_is_the_guides(year, kind, taxable, credit):
    received = 1_000
    tax = received * effective_tax_rate(kind, 0.4571, 'quebec', year=year)
    federal_credit = received * taxable * FEDERAL[kind]
    assert received * taxable * 0.4571 - federal_credit - tax == pytest.approx(
        received * credit, abs=0.01)


@pytest.mark.parametrize('province, eligible, other', [
    # Forms 5009-D (2025) and 5010-D (2025).
    ('alberta', 0.0812, 0.0218),
    ('bc', 0.12, 0.0196),
])
def test_provinces_without_tables_use_their_2025_form(province, eligible, other):
    from countries.canada.income_type import _provincial_dtc_fallback
    assert _provincial_dtc_fallback(province) == {
        'eligible_dtc_rate': eligible, 'non_eligible_dtc_rate': other}
