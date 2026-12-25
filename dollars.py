"""One convention for the amounts of a household document (issue #649).

A nominal document states its amounts in dollars of its ``as_of`` date, and they grow
with ``assumptions.inflation``. A real document states them in constant dollars, and
nothing grows. This is the only module that applies inflation to a declared amount: the
start of each year converts the household once, and the rules read amounts already in
that year's dollars. A rule never sees the rate, so no amount can grow twice.

Three kinds of amounts are never converted here:

- pay from work, which grows with ``assumptions.salary_growth``;
- payments fixed by a contract, such as a loan payment or an insurance premium;
- an amount with its own single date, which is in dollars of that date.

Published figures (tax brackets, OAS, contribution limits) are projected by
``tax_data``, at the rate ``price_growth`` gives it.
"""
import copy
from typing import Dict

# The yearly amounts of a property, by the block that holds them.
_PROPERTY_AMOUNTS = {
    'rental': ('gross_rent_annual', 'expenses_annual'),
    'carrying_costs': ('annual_amount',),
}
# Amounts of ``assumptions.retirement`` that are income or spending levels.
_RETIREMENT_AMOUNTS = ('spending_target', 'oas_annual_max', 'oas_clawback_threshold',
                       'bracket_fill_target')


def price_growth(config) -> float:
    """How much prices rise each year in the dollars this household is stated in."""
    return 0.0 if config.dollar_basis == 'real' else config.inflation


def in_dollars_of(amount: float, years: int, growth: float) -> float:
    """``amount`` after ``years`` years of prices rising by ``growth``."""
    return amount * (1 + growth) ** years


def _grown(block: Dict, keys, years: int, growth: float) -> Dict:
    """A copy of ``block`` with these amounts converted. A key that is absent or null
    stays so: only the engine's own reader may say what a missing amount means."""
    return {**block, **{key: in_dollars_of(block[key], years, growth)
                        for key in keys if block.get(key) is not None}}


def _pension_years(member: Dict, year: int, start_year: int) -> int:
    """Years since an indexed employer pension began to rise: since its first payment,
    or since the document's date when it was already paid by then."""
    from countries.canada.retirement_transition import DEFAULT_RETIREMENT_AGE
    first_payment = (member.get('birth_year', 0)
                     + member.get('retirement_age', DEFAULT_RETIREMENT_AGE))
    return max(0, start_year + year - max(start_year, first_payment))


def member_amounts(member: Dict, year: int, start_year: int, growth: float) -> Dict:
    """``member`` with its pensions in dollars of year ``year`` of the projection."""
    member = _grown(member, ('cpp_monthly_estimated',), year, growth)
    if member.get('pension_indexed'):
        member = _grown(member, ('pension_income_annual',),
                        _pension_years(member, year, start_year), growth)
    return member


def _property(prop: Dict, year: int, growth: float) -> Dict:
    return {**prop, **{name: _grown(prop[name], keys, year, growth)
                       for name, keys in _PROPERTY_AMOUNTS.items() if prop.get(name)}}


def amounts_of_the_year(config, year: int):
    """The household of ``config`` with its yearly amounts in dollars of year ``year``
    of the projection (0 is the year of the document). ``config`` is left as it is."""
    growth = price_growth(config)
    if year == 0 or growth == 0:
        return config
    this_year = copy.copy(config)
    if config.living_costs is not None:
        this_year.living_costs = in_dollars_of(config.living_costs, year, growth)
    this_year.expense_segments = [
        _grown(segment, ('amount',), year, growth) for segment in config.expense_segments]
    this_year.gifts = [_grown(gift, ('amount',), year, growth) for gift in config.gifts]
    this_year.properties = [_property(prop, year, growth) for prop in config.properties]
    this_year.family_members = [
        member_amounts(member, year, config.start_year, growth) for member in config.family_members]
    if config.retirement_data:
        this_year.retirement_data = _grown(
            config.retirement_data, _RETIREMENT_AMOUNTS, year, growth)
    return this_year
