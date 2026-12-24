"""A cottage or a rental for ``calculator_household``.

It is worth 400,000 and has no gain. Unless a test says otherwise, its loan is
300,000 at 0%.
"""

from calculator_household import SELL, SELLING_COSTS, both, money

BUY = 2028
VALUE = 400_000
LOAN = 300_000
CLOSING_COSTS = 10_000
RENT = 30_000
RENTAL_EXPENSES = 8_000


def second_property(kind='recreational', *, bought=True, loan=None, rate=0.0,
                    years=25, sold=False, selling_costs=SELLING_COSTS,
                    yearly_costs=None, owner=None):
    """A cottage, or a rental with ``kind='rental'``, owned half and half."""
    prop = {
        'id': 'second', 'kind': kind, 'value': money(VALUE), 'acb': VALUE,
        'owner': owner or both(), 'designated_principal_residence_years': []}
    if kind == 'rental':
        prop['rental'] = {'gross_rent_annual': RENT,
                          'expenses_annual': RENTAL_EXPENSES, 'as_of': '2026-06-30'}
    if bought:
        prop['purchase'] = {'date': f'{BUY}-06-30', 'closing_costs': CLOSING_COSTS}
        if loan is not None:
            prop['purchase']['financing'] = {
                'mortgage_amount': loan, 'rate': rate, 'rate_type': 'fixed',
                'amortization_years': years}
    if sold:
        prop['sale'] = {'year': SELL, 'selling_costs': selling_costs}
    if yearly_costs is not None:
        prop['carrying_costs'] = {'annual_amount': yearly_costs,
                                  'fraction_of_value': None}
    return prop


def owed_at_the_start(balance=LOAN, monthly=1_000, owner=None, kind='mortgage'):
    """A debt on the second property that exists when the projection begins."""
    debt = {'id': 'second_loan', 'owner': owner or both(), 'kind': kind,
            'balance': money(balance), 'rate': 0.0, 'rate_type': 'fixed',
            'collateral': 'second'}
    if kind == 'mortgage':
        debt.update(amortization={'years': 25, 'payment_monthly': monthly},
                    renewal_date='2030-09-01', term_start_date='2025-09-01')
    else:
        debt.update(limit=100_000, rate_type='variable', readvanceable=False,
                    capitalize_interest=False)
    return debt
