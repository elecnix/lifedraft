"""At death, the gain of a property goes to the returns of its own owners (#767).

The home of ``calculator_household`` belongs to both adults, half each, and is worth
650,000. It must not change how a cottage's gain is split. The projection is one year
long, so the last year is 2026, and there is no other income on the final returns.
"""

import pytest

from calculator_household import both, config, household
from model_fidelity import active_approximations
from objective import compute_after_tax_estate, objective_cfg, plan_from_config
from second_property_household import VALUE, second_property
from simulation import FamilySimulation


def tax(income):
    """Combined tax of 2026 in Quebec, up to 181,440, with no credits: 14%, 20.5% and
    26% federal less the 16.5% abatement, and 14%, 19%, 24% and 25.75%.
    https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
    https://www.revenuquebec.ca/en/individuals/income-tax-rates/
    """
    assert income <= 181_440
    federal = [(0, 0.14), (58_523, 0.205), (117_045, 0.26)]
    quebec = [(0, 0.14), (54_345, 0.19), (108_680, 0.24), (132_245, 0.2575)]

    def progressive(brackets):
        ends = [start for start, _ in brackets[1:]] + [income]
        return sum(rate * max(0, min(end, income) - start)
                   for (start, rate), end in zip(brackets, ends))
    return progressive(federal) * (1 - 0.165) + progressive(quebec)


def shares(first, second):
    return {'joint': [{'person': 'p1', 'pct': first}, {'person': 'p2', 'pct': second}]}


def estate(*properties):
    cfg = config(household(*properties), years=1)
    return compute_after_tax_estate(FamilySimulation(cfg).run(), objective_cfg(cfg))


def cottage(owner, cost, name='second'):
    return {**second_property(bought=False, owner=owner), 'acb': cost, 'id': name}


@pytest.mark.parametrize('owner, first', [
    (both(), 0.5), ('p1', 1), ('p2', 0), (shares(0.7, 0.3), 0.7)],
    ids=['both', 'first', 'second', '70/30'])
def test_the_gain_goes_to_the_owners(owner, first):
    taxable = (VALUE - 100_000) / 2
    assert estate(cottage(owner, 100_000)).taxable_property_tax == pytest.approx(
        tax(taxable * first) + tax(taxable * (1 - first)), abs=2)


def test_two_cottages_go_to_two_owners():
    """Gains of 300,000 and 100,000, half taxed."""
    result = estate(cottage('p1', 100_000, 'hers'), cottage('p2', 300_000, 'theirs'))
    assert result.taxable_property_tax == pytest.approx(
        tax(150_000) + tax(50_000), abs=2)
    assert result.taxable_property_gross == 2 * VALUE


@pytest.mark.parametrize('home_is_designated', [True, False])
@pytest.mark.parametrize('kind', ['cottage', 'rental'])
def test_a_loss_does_not_lower_the_gain_of_another_property(kind, home_is_designated):
    """The first cottage gained 300,000 and the home nothing. The other property lost
    100,000, which counts for nothing: a personal-use property has no loss, and neither
    has a rental building.
    https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4037/capital-gains.html
    """
    other = (cottage(both(), 500_000, 'other') if kind == 'cottage' else
             {**second_property('rental', bought=False, owner=both()),
              'acb': 500_000, 'id': 'other'})
    doc = household(cottage(both(), 100_000), other)
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home['acb'] = home['value']['amount']
    if not home_is_designated:
        home['designated_principal_residence_years'] = []
    cfg = config(doc, years=1)
    result = compute_after_tax_estate(FamilySimulation(cfg).run(), objective_cfg(cfg))
    assert result.taxable_property_tax == pytest.approx(2 * tax(75_000), abs=2)


@pytest.mark.parametrize('owner, first', [(both(), 0.5), ('p1', 1), ('p2', 0)],
                         ids=['both', 'first', 'second'])
def test_the_claimed_depreciation_goes_to_the_owners(owner, first):
    """100,000 claimed before 2026, and 4% of the 300,000 left in 2026."""
    rental = second_property('rental', bought=False, owner=owner)
    rental['rental']['cca'] = {'capital_cost': VALUE, 'opening_ucc': 300_000,
                               'rate': 0.04}
    assert estate(rental).cca_recapture_tax == pytest.approx(
        tax(112_000 * first) + tax(112_000 * (1 - first)), abs=2)


def test_a_home_that_is_not_exempt_goes_to_its_own_owners():
    """The home's gain of 100,000 is shared. The cottage's 200,000 is not."""
    doc = household(cottage('p1', 200_000))
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home.update(acb=550_000, designated_principal_residence_years=[])
    cfg = config(doc, years=1)
    result = compute_after_tax_estate(FamilySimulation(cfg).run(), objective_cfg(cfg))
    assert result.taxable_property_tax == pytest.approx(
        tax(100_000 + 25_000) + tax(25_000), abs=2)


def test_an_unknown_key_of_the_estate_block_is_refused():
    with pytest.raises(ValueError, match='spousal_rolover'):
        plan_from_config({'estate': {'spousal_rolover': False}})


@pytest.mark.parametrize('kind, changes, told', [
    ('rental', {'acb': 500_000}, True),
    ('rental', {'appreciation_rate': -0.02}, True),
    ('rental', {}, False),
    ('cottage', {'acb': 500_000}, False)],
    ids=['below its cost', 'losing value', 'at its cost', 'a cottage'])
def test_the_report_says_that_a_loss_on_the_land_is_left_out(kind, changes, told):
    prop = {**second_property(*(['rental'] if kind == 'rental' else []),
                              bought=False, owner=both()), 'acb': VALUE, **changes}
    limits = active_approximations(config(household(prop), years=1).to_dict())
    assert ('rental_land_loss_left_out' in [limit.id for limit in limits]) is told
