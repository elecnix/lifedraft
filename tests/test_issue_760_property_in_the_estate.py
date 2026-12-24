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
