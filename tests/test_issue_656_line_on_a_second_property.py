"""Issue #656: a line of credit secured by a rental or a cottage is that property's debt.

Every expected amount is calculated by hand in the test. See
``second_property_household`` for the household.
"""

import pytest

from calculator_household import (
    SELL, START, accounts, both, config, home_loan, household, money, net_worth, run,
)
from contract_errors import ContractAdaptationError
from model_fidelity import active_approximations
from objective import compute_after_tax_estate, objective_cfg
from second_property_household import owed_at_the_start, second_property
from simulation import FamilySimulation

DRAWN = 100_000
INTEREST = 6_000

both_modes = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
both_kinds = pytest.mark.parametrize('kind', ['recreational', 'rental'])


def _line(balance=DRAWN, limit=DRAWN, portion=0.0, capitalized=False, **changes):
    return {**owed_at_the_start(kind='heloc', balance=balance), 'limit': limit,
            'rate': 0.06, 'capitalize_interest': capitalized,
            'deductibility': {'investment_portion': portion,
                              'personal_portion': 1.0 - portion}, **changes}


def _owned(kind='rental', *loans, **kwargs):
    return household(second_property(kind, bought=False, **kwargs),
                     loans=[home_loan(), *loans])


@both_modes
@both_kinds
def test_its_interest_is_paid_and_its_balance_stays_owed_once(kind, time_step):
    """100,000 at 6% costs 6,000 a year."""
    clear = run(_owned(kind), time_step=time_step)
    owing = run(_owned(kind, _line()), time_step=time_step)
    for n, year in enumerate(range(START, START + 10), start=1):
        assert owing[year].debt_service - clear[year].debt_service == pytest.approx(
            INTEREST, abs=0.01), year
        assert owing[year].total_debt - clear[year].total_debt == pytest.approx(
            DRAWN, abs=0.01), year
        assert accounts(clear[year]) - accounts(owing[year]) == pytest.approx(
            INTEREST * n, abs=0.01), year
        assert net_worth(clear[year]) - net_worth(owing[year]) == pytest.approx(
            DRAWN + INTEREST * n, abs=0.01), year


@both_modes
def test_interest_is_added_up_to_the_limit_then_paid(time_step):
    """90,000 at 6% with a limit of 100,000. The first year adds 5,400. The second
    year's interest is 5,724: 4,600 fits under the limit and 1,124 is paid. Then
    6,000 is paid every year."""
    clear = run(_owned(), time_step=time_step)
    owing = run(_owned('rental', _line(balance=90_000, capitalized=True)),
                time_step=time_step)
    expected = {START: (95_400, 0, 0), START + 1: (100_000, 1_124, 1_124),
                START + 2: (100_000, 6_000, 7_124), START + 3: (100_000, 6_000, 13_124)}
    for year, (balance, paid, paid_so_far) in expected.items():
        assert owing[year].total_debt - clear[year].total_debt == pytest.approx(
            balance, abs=0.01), year
        assert owing[year].debt_service - clear[year].debt_service == pytest.approx(
            paid, abs=0.01), year
        assert accounts(clear[year]) - accounts(owing[year]) == pytest.approx(
            paid_so_far, abs=0.01), year


@both_kinds
def test_a_sale_repays_it_once(kind):
    """The last interest is paid in the year of the sale."""
    clear = run(_owned(kind, sold=True))
    owing = run(_owned(kind, _line(), sold=True))
    assert owing[SELL - 1].total_debt - clear[SELL - 1].total_debt == pytest.approx(
        DRAWN, abs=0.01)
    interest = INTEREST * (SELL - START + 1)
    for year in range(SELL, START + 10):
        assert owing[year].total_debt == pytest.approx(clear[year].total_debt, abs=0.01)
        assert net_worth(clear[year]) - net_worth(owing[year]) == pytest.approx(
            DRAWN + interest, abs=0.01), year


@both_kinds
def test_the_estate_is_lower_by_the_balance_and_the_interest_paid(kind):
    estates = []
    for doc in (_owned(kind), _owned(kind, _line())):
        cfg = config(doc)
        estates.append(compute_after_tax_estate(
            FamilySimulation(cfg).run(), objective_cfg(cfg)).net_estate)
    assert estates[0] - estates[1] == pytest.approx(DRAWN + 10 * INTEREST, abs=0.01)


@both_modes
@pytest.mark.parametrize('portion', [0.0, 0.4, 1.0])
def test_only_the_portion_invested_in_the_rental_lowers_the_tax(portion, time_step):
    clear = run(_owned(), time_step=time_step)[START]
    owing = run(_owned('rental', _line(portion=portion)), time_step=time_step)[START]
    assert owing.rental_interest_deductible == pytest.approx(INTEREST * portion, abs=0.01)
    saved = net_worth(owing) - (net_worth(clear) - DRAWN - INTEREST)
    assert 0.25 * INTEREST * portion <= saved + 0.01
    assert saved <= 0.54 * INTEREST * portion + 0.01


def test_a_mortgage_and_a_line_on_one_rental_are_added():
    """The mortgage's interest is 6,000 and all deductible. Half of the line's is."""
    mortgage = {**owed_at_the_start(balance=120_000, monthly=1_000), 'id': 'other_loan',
                'rate': 0.05}
    clear = run(_owned())[START]
    owing = run(_owned('rental', _line(portion=0.5), mortgage))[START]
    assert owing.debt_service - clear.debt_service == pytest.approx(
        12_000 + INTEREST, abs=0.01)
    assert owing.rental_interest_deductible == pytest.approx(6_000 + 3_000, abs=0.01)
    assert owing.total_debt - clear.total_debt == pytest.approx(
        114_000 + DRAWN, abs=0.01)


def test_the_home_and_the_rental_can_each_have_a_line():
    """The home's line keeps its own limit, and the rental's is left out of it."""
    homes = {**_line(balance=0, limit=80_000), 'id': 'home_line',
             'collateral': 'principal_residence'}
    alone, two = config(_owned('rental', homes)), config(_owned('rental', homes, _line()))
    assert alone.margin_available == two.margin_available == 80_000
    assert two.heloc_opening_balance == alone.heloc_opening_balance
    clear, owing = run(_owned('rental', homes)), run(_owned('rental', homes, _line()))
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        DRAWN, abs=0.01)


def _tenants(*loans):
    """The couple rents its home and owns only the rental."""
    doc = _owned('rental', *loans)
    doc['properties'] = [p for p in doc['properties'] if p['kind'] != 'principal']
    doc['liabilities'] = list(loans)
    return doc


@both_modes
def test_a_couple_without_a_home_can_owe_a_line_on_its_rental(time_step):
    clear = run(_tenants(), time_step=time_step)
    owing = run(_tenants(_line()), time_step=time_step)
    for n, year in enumerate(range(START, START + 10), start=1):
        assert owing[year].total_debt - clear[year].total_debt == pytest.approx(
            DRAWN, abs=0.01), year
        assert net_worth(clear[year]) - net_worth(owing[year]) == pytest.approx(
            DRAWN + INTEREST * n, abs=0.01), year
    assert not config(_tenants(_line(balance=0))).margin_available


@pytest.mark.parametrize('kind, line, message', [
    ('rental', _line(deductibility=None), 'second_loan.*deductibility'),
    ('recreational', _line(portion=0.5), 'second_loan.*investment_portion.*0'),
    ('rental', _line(limit=80_000), 'second_loan.*above its own limit'),
    ('rental', _line(owner='p1'), "second_loan.*same `owner`"),
    # The rental is worth 400,000: 65% is 260,000 and 80% is 320,000.
    ('rental', _line(limit=260_001), "second.*revolving-only ceiling.*260,000"),
], ids=['no deductibility', 'cottage', 'over the limit', 'not the owners', '65%'])
def test_a_line_the_model_cannot_follow_is_refused(kind, line, message):
    line = {name: value for name, value in line.items() if value is not None}
    with pytest.raises(ContractAdaptationError, match=f'(?s){message}'):
        config(_owned(kind, line))


@pytest.mark.parametrize('limit, fits', [(200_000, True), (200_001, False)])
def test_its_limit_and_the_mortgage_fit_in_80_percent_of_its_own_property(limit, fits):
    """The rental is worth 400,000, so 120,000 of mortgage leaves 200,000."""
    mortgage = {**owed_at_the_start(balance=120_000), 'id': 'other_loan'}
    doc = _owned('rental', _line(limit=limit), mortgage)
    if fits:
        config(doc)
    else:
        with pytest.raises(ContractAdaptationError, match="'second'.*320,000"):
            config(doc)


def test_its_limit_is_not_checked_against_the_home():
    """65% of the home, worth 100,000, would be 65,000. The rental allows 260,000."""
    doc = _owned('rental', _line())
    doc['liabilities'] = [_line()]
    doc['properties'][0]['value'] = money(100_000)
    config(doc)


def test_a_rental_with_no_rent_declared_cannot_deduct_its_line():
    """Without a rent, nothing would deduct the interest, as on a cottage."""
    doc = _owned('rental', _line(portion=1.0))
    rental, = (prop for prop in doc['properties'] if prop['id'] == 'second')
    del rental['rental']
    with pytest.raises(ContractAdaptationError, match='second_loan.*earns no rent'):
        config(doc)


def test_a_line_drawn_on_a_rental_bought_later_is_refused():
    doc = household(second_property('rental'), loans=[home_loan(), _line()])
    with pytest.raises(ContractAdaptationError, match='second_loan.*bought later'):
        config(doc)


@pytest.mark.parametrize('line, unused, stays', [
    (None, False, False),
    (_line(balance=0), True, False),
    (_line(balance=60_000), True, True),
    (_line(), False, True),
], ids=['no line', 'nothing drawn', 'part drawn', 'all drawn'])
def test_the_report_says_what_the_line_does_not_do(line, unused, stays):
    doc = _owned('rental', *([] if line is None else [line]))
    shown = [limit.id for limit in active_approximations(config(doc).to_dict())]
    assert ('line_on_another_property_is_unused' in shown) == unused
    assert ('line_on_another_property_stays_owed' in shown) == stays


def test_the_line_of_half_a_cottage_is_the_borrowers_debt():
    """The first adult owns half of the cottage with a child, and the couple borrowed
    the whole 100,000. So the couple owes all of it."""
    owner = {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'ca', 'pct': 0.5}]}
    clear = run(_owned('recreational', owner=owner))
    owing = run(_owned('recreational', _line(owner=both()), owner=owner))
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        DRAWN, abs=0.01)
