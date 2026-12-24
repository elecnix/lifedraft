"""Issue #661: a mortgage already owed on a second property is repaid.

Every expected amount is calculated by hand in the test. See
``second_property_household`` for the household.
"""

import pytest

from contract_errors import ContractAdaptationError
from objective import compute_after_tax_estate, objective_cfg
from second_property_household import (
    LIVING_COSTS, LOAN, START,
    accounts, config, home_loan, household, net_worth, owed_at_the_start, run, second_property,
)
from simulation import FamilySimulation
from simulation_state import SimState


def _owned(kind='recreational', loan=None, **kwargs):
    return household(second_property(kind, bought=False, **kwargs),
                     loans=[home_loan()] + ([] if loan is None else [loan]))


@pytest.fixture(scope='module')
def free():
    return run(_owned())


def test_it_is_repaid_every_year(free):
    """1,000 a month leaves 288,000 after a year and 180,000 after ten."""
    owing = run(_owned(loan=owed_at_the_start()))
    for n, year in enumerate(range(START, START + 10), start=1):
        assert owing[year].debt_service - free[year].debt_service == pytest.approx(
            12_000, abs=0.01), year
        assert owing[year].total_debt - free[year].total_debt == pytest.approx(
            LOAN - 12_000 * n, abs=0.01), year
        assert accounts(free[year]) - accounts(owing[year]) == pytest.approx(
            12_000 * n, abs=0.01), year
        assert net_worth(free[year]) - net_worth(owing[year]) == pytest.approx(
            LOAN, abs=0.01), year


def test_the_opening_state_owes_it():
    state = SimState.initial(config(_owned(loan=owed_at_the_start())))
    clear = SimState.initial(config(_owned()))
    assert state.total_debt() - clear.total_debt() == LOAN
    assert state.total_assets() == clear.total_assets()


def test_the_opening_reserve_covers_its_payments():
    """Twelve months of the 12,000 of yearly payments are 12,000 more to hold."""
    reserves = []
    for loan in (None, owed_at_the_start()):
        doc = _owned(loan=loan)
        doc['assumptions']['emergency_reserve'] = {
            'target_months': 12, 'held_in': 'p1_tfsa', 'instrument': 'cash',
            'rate': 0.0, 'replenish_priority': 1}
        reserves.append(SimState.initial(config(doc)).emergency_reserve_balance)
    assert reserves[0] >= LIVING_COSTS
    assert reserves[1] - reserves[0] == pytest.approx(12_000, abs=0.01)


def test_the_estate_is_lower_by_the_amount_borrowed():
    """What was repaid left the TFSA, and what is left is owed at death."""
    estates = []
    for doc in (_owned(), _owned(loan=owed_at_the_start())):
        cfg = config(doc)
        estates.append(compute_after_tax_estate(
            FamilySimulation(cfg).run(), objective_cfg(cfg)).net_estate)
    assert estates[0] - estates[1] == pytest.approx(LOAN, abs=0.01)


def test_the_borrowers_share_is_the_debts_not_the_propertys():
    """The first adult owns half of the cottage with a child, and the couple
    borrowed the whole 300,000. So the couple owes all of it, not half."""
    owner = {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'ca', 'pct': 0.5}]}
    clear = run(_owned(owner=owner))
    owing = run(_owned(loan=owed_at_the_start(), owner=owner))
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        288_000, abs=0.01)


def test_a_rental_whose_borrower_is_not_its_owner_is_refused():
    """The interest would be deductible, and it is not clear for whom."""
    with pytest.raises(ContractAdaptationError, match='second_loan'):
        config(_owned('rental', loan=owed_at_the_start(owner='p1')))


def test_a_line_drawn_on_a_rental_is_refused():
    with pytest.raises(ContractAdaptationError, match='second_loan'):
        config(_owned('rental', loan=owed_at_the_start(kind='heloc', balance=50_000)))


def test_a_line_with_nothing_drawn_is_accepted():
    line = owed_at_the_start(kind='heloc', balance=0)
    assert run(_owned('rental', loan=line))[START].total_debt == pytest.approx(
        run(_owned('rental'))[START].total_debt, abs=0.01)
