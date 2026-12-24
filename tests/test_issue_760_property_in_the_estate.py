"""What the heirs receive for a cottage or a rental (#760, #761).

The household of ``calculator_household`` ends in 2035 with money in its TFSA
only, so a property's gain is the only income on the two final tax returns.
"""

import pytest

from calculator_household import (
    HOME, config, household)
from objective import compute_after_tax_estate, objective_cfg
from retirement_analysis import estate_of
from second_property_household import VALUE, second_property
from simulation import FamilySimulation

END = 2035

# Every way the program asks for the estate.
SETTINGS = pytest.mark.parametrize('estate_from', [
    lambda results, cfg: compute_after_tax_estate(results, cfg.to_dict()),
    lambda results, cfg: compute_after_tax_estate(results, objective_cfg(cfg)),
    estate_of,
], ids=['whole configuration', 'optimizers', 'retirement analysis'])


def estate(estate_from, doc, years=10):
    cfg = config(doc, years)
    return estate_from(FamilySimulation(cfg).run(), cfg)


def heirs_get(estate_from, *properties, **options):
    return estate(estate_from, household(*properties), **options).net_estate


def bought_in(year, **facts):
    prop = second_property()
    prop['purchase'] = {'year': year, 'closing_costs': 0}
    prop.update(facts)
    return prop


# --- #760: a purchase after the end ---

@SETTINGS
def test_a_property_bought_after_the_end_is_not_in_the_estate(estate_from):
    nothing = heirs_get(estate_from)
    assert heirs_get(estate_from, bought_in(END + 1)) == nothing
    assert heirs_get(estate_from, bought_in(END)) == pytest.approx(nothing, abs=0.01)


@SETTINGS
def test_an_exempt_cottage_bought_after_the_end_is_not_in_the_estate(estate_from):
    """The family designates it, so the exemption is shared by the year."""
    cottage = bought_in(END + 1, designated_principal_residence_years=[
        {'from': '2000-01-01', 'to': '2002-12-31'}])
    doc, alone = household(cottage), household()
    for each in (doc, alone):
        home = next(p for p in each['properties'] if p['kind'] == 'principal')
        home['acb'] = HOME
    assert estate(estate_from, doc).net_estate == estate(estate_from, alone).net_estate


# --- #761: growth ---

# 14% federal less the 16.5% abatement, and 14% in Quebec, up to 54,345 in 2026.
# https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
# https://www.revenuquebec.ca/en/individuals/income-tax-rates/
FIRST_RATE = 0.14 * (1 - 0.165) + 0.14

GROWTH = 0.04


def tax_on_growth(growth):
    """Half of the gain is taxed, half of that on each return, in the first bracket."""
    assert growth / 4 < 54_345
    return growth / 2 * FIRST_RATE


@SETTINGS
@pytest.mark.parametrize('bought, years', [(None, 9), (2030, 5)])
def test_the_heirs_receive_the_growth_less_its_tax(estate_from, bought, years):
    growth = VALUE * ((1 + GROWTH) ** years - 1)
    prop = second_property(bought=False) if bought is None else bought_in(bought)
    flat = heirs_get(estate_from, prop)
    grown = heirs_get(estate_from, {**prop, 'appreciation_rate': GROWTH})
    assert grown - flat == pytest.approx(growth - tax_on_growth(growth), abs=1)


@SETTINGS
def test_a_falling_value_lowers_the_estate(estate_from):
    prop = second_property(bought=False)
    fallen = heirs_get(estate_from, {**prop, 'appreciation_rate': -0.05})
    assert heirs_get(estate_from, prop) - fallen == pytest.approx(
        VALUE * (1 - 0.95 ** 9), abs=0.01)


@SETTINGS
def test_an_exempt_cottage_gives_its_whole_growth(estate_from):
    cottage = second_property(bought=False)
    cottage['designated_principal_residence_years'] = [
        {'from': '2000-01-01', 'to': None}]

    def with_growth(rate):
        doc = household({**cottage, 'appreciation_rate': rate})
        home = next(p for p in doc['properties'] if p['kind'] == 'principal')
        home.update(acb=HOME, designated_principal_residence_years=[])
        return estate(estate_from, doc).net_estate
    assert with_growth(GROWTH) - with_growth(0.0) == pytest.approx(
        VALUE * ((1 + GROWTH) ** 9 - 1), abs=0.01)


@SETTINGS
def test_depreciation_is_taxed_up_to_the_value_at_death(estate_from):
    """Worth less than its cost, the rental gives back only part of the claims."""
    rental = second_property('rental', bought=False)
    rental['appreciation_rate'] = -0.03
    rental['rental']['cca'] = {'capital_cost': VALUE, 'opening_ucc': 300_000,
                               'rate': 0.04}
    given_back = VALUE * 0.97 ** 9 - 300_000 * 0.96 ** 10
    assert given_back / 2 < 54_345
    assert estate(estate_from, household(rental)).cca_recapture_tax == pytest.approx(
        given_back * FIRST_RATE, abs=1)
