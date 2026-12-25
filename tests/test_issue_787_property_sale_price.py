"""A property sold during the projection is taxed like every other sale of the year (#787)."""
import pytest

from countries.canada.withdrawal_tax import BracketTax
from test_issue_691_emergency_sale_tax import MODES, first_year, retired


def rental(price, cost, *, building=150_000, undepreciated=110_000):
    """The first adult's rental, sold in 2026. It earns no rent, so no depreciation is claimed that year."""
    owners = {'primary': 1.0}
    return {'id': 'rental', 'value_share': price, 'acb_share': cost, 'secured_share': 0.0, 'net_equity': price,
            'rental': {'gross_rent_annual': 0, 'expenses_annual': 0, 'mortgage_interest_annual': 0, 'owner_roles': owners,
                       'cca': {'class': 1, 'rate': .04, 'capital_cost': building, 'opening_ucc': undepreciated}},
            'sale': {'year': 2026, 'selling_costs': 0.0, 'owner_roles': owners,
                     'designated_principal_residence_years': []}}


@MODES
@pytest.mark.parametrize('price, cost, gain, depreciation', [
    (300_000, 200_000, 50_000, 40_000),
    (90_000, 90_000, 0, -20_000),
])
def test_depreciation_taken_back_is_ordinary_income(monkeypatch, mode, price, cost, gain, depreciation):
    """An emergency sale of everything asks for the tax last, so it sees all the income of the year."""
    asked = []
    real = BracketTax.__call__

    def listen(self, incomes):
        asked.append(incomes)
        return real(self, incomes)
    monkeypatch.setattr(BracketTax, '__call__', listen)
    first_year(mode, [retired('primary', 10_000, rrsp_balance=50_000)], properties=[rental(price, cost)], expense=900_000)
    income = asked[-1]['primary']
    assert income.rrsp == pytest.approx(50_000)
    assert (income.taxable_gains, income.other) == pytest.approx((gain, depreciation))
