"""In which years a declared property is owned (#667), and what it is worth (#761).

The rent, the yearly costs, the mortgage, the equity, the sale and the estate all
read their years here, so none of them can go on after the property is sold.

A purchase counts for the whole of its calendar year. So does a sale: the
property brings its rent and costs its payments until December 31, then the sale
repays what is still owed. ``prop`` is one entry of ``SimulationConfig.properties``
or, for the home, ``{'sale': config.principal_sale}``.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


def owned_from(prop: Dict[str, Any], start_year: int) -> int:
    """The first year of ownership: the purchase, else the projection's start."""
    purchase = prop.get('purchase')
    return start_year if purchase is None else purchase['year']


def owned_during(prop: Dict[str, Any], calendar_year: int) -> bool:
    """Whether the year has the property's rent, costs and payments.

    The years of the purchase and of the sale both do.
    """
    purchase = prop.get('purchase')
    if purchase is not None and calendar_year < purchase['year']:
        return False
    sale = prop.get('sale')
    return sale is None or calendar_year <= sale['year']


def owned_at_year_end(prop: Dict[str, Any], calendar_year: int) -> bool:
    """Whether the property is still on the balance sheet on December 31.

    It no longer is in the year of its sale.
    """
    sale = prop.get('sale')
    sold_this_year = sale is not None and calendar_year == sale['year']
    return owned_during(prop, calendar_year) and not sold_this_year


def value_in(prop: Dict[str, Any], calendar_year: int, start_year: int) -> float:
    """The couple's share of what the property is worth that year.

    It grows from the year after the purchase, or after the projection's start.
    """
    rate = prop.get('appreciation_rate')
    if rate is None or rate == 0.0:
        return prop['value_share']
    years_held = max(0, calendar_year - owned_from(prop, start_year))
    return prop['value_share'] * ((1.0 + rate) ** years_held)


def loan_of(prop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The couple's share of the mortgage on the property, with its yearly schedule:
    the one it already owes (#661), or the one taken out to buy it later (#967).

    Its balance is a debt of its own, in ``second_property_mortgage_balances``.
    """
    opening = prop.get('opening_loan')
    if opening is not None:
        return opening
    return prop.get('purchase', {}).get('financing')


def loan_in(prop: Dict[str, Any], calendar_year: int) -> Optional[Dict[str, float]]:
    """That year's line of the schedule. None before the loan and once it is repaid."""
    loan = loan_of(prop)
    if loan is None:
        return None
    return next((year for year in loan['schedule'] if year['year'] == calendar_year), None)


def down_payment(prop: Dict[str, Any]) -> float:
    """What the household pays for a property bought later: the price less the loan."""
    loan = loan_of(prop)
    return prop['value_share'] - (0.0 if loan is None else loan['mortgage_amount'])


def credit_line_is_closed(config, calendar_year: int) -> bool:
    """Whether the property that secures the separate line of credit is sold.

    The line closes in the year of the sale, which repays it (#724).
    """
    sales = [prop.get('sale') for prop in config.properties
             if prop.get('secures_credit_line')]
    if config.credit_facility_secured:
        sales.append(config.principal_sale)
    return any(sale is not None and calendar_year >= sale['year'] for sale in sales)
