"""Issue #661: a mortgage already owed on a second property is repaid.

Every expected amount is calculated by hand in the test. See
``second_property_household`` for the household.
"""

import pytest

from calculator_household import (
    LIVING_COSTS, START, accounts, config, home_loan, household, net_worth, run,
)
from contract_errors import ContractAdaptationError
from model_fidelity import active_approximations
from objective import compute_after_tax_estate, objective_cfg
from second_property_household import LOAN, owed_at_the_start, second_property
from simulation import FamilySimulation
from simulation_state import SimState


def _owned(kind='recreational', loan=None, **kwargs):
    return household(second_property(kind, bought=False, **kwargs),
                     loans=[home_loan()] + ([] if loan is None else [loan]))


both_modes = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


@both_modes
def test_it_is_repaid_every_year(time_step):
    """1,000 a month leaves 288,000 after a year and 180,000 after ten."""
    free = run(_owned(), time_step=time_step)
    owing = run(_owned(loan=owed_at_the_start()), time_step=time_step)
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


@pytest.mark.parametrize('kind', ['recreational', 'rental'])
def test_the_estate_is_lower_by_the_amount_borrowed(kind):
    """What was repaid left the TFSA, and what is left is owed at death."""
    estates = []
    for doc in (_owned(kind), _owned(kind, loan=owed_at_the_start())):
        cfg = config(doc)
        estates.append(compute_after_tax_estate(
            FamilySimulation(cfg).run(), objective_cfg(cfg)).net_estate)
    assert estates[0] - estates[1] == pytest.approx(LOAN, abs=0.01)


def test_the_yearly_result_and_the_state_owe_the_same():
    simulation = FamilySimulation(config(_owned(loan=owed_at_the_start())))
    last = simulation.run()[-1]
    assert last.total_debt == pytest.approx(simulation._state.total_debt(), abs=0.01)
    assert last.total_assets == pytest.approx(simulation._state.total_assets(), abs=0.01)


@both_modes
def test_the_interest_of_a_rental_is_paid_once_and_lowers_the_tax(time_step):
    """300,000 at 5% costs 15,000 the first year. It is inside the 24,000 paid and
    comes off the taxed rent, and not off the cash a second time."""
    loan = {**owed_at_the_start(monthly=2_000), 'rate': 0.05}
    clear = run(_owned('rental'), time_step=time_step)[START]
    owing = run(_owned('rental', loan=loan), time_step=time_step)[START]
    interest = owing.second_property_mortgage_interest
    assert 14_000 < interest <= 15_000
    assert owing.debt_service - clear.debt_service == pytest.approx(24_000, abs=0.01)
    assert owing.rental_interest_deductible == pytest.approx(interest, abs=0.01)
    saved = net_worth(owing) - (net_worth(clear) - LOAN - interest)
    assert 0 < saved < interest


def test_two_mortgages_on_one_property_are_added():
    second = {**owed_at_the_start(balance=100_000, monthly=500), 'id': 'other_loan'}
    doc = _owned(loan=owed_at_the_start(balance=200_000))
    doc['liabilities'].append(second)
    clear, owing = run(_owned()), run(doc)
    assert owing[START].debt_service - clear[START].debt_service == pytest.approx(
        18_000, abs=0.01)
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        282_000, abs=0.01)


def test_it_is_not_taken_for_the_mortgage_of_a_home_that_has_none():
    clear = run(household(second_property(bought=False)))
    doc = household(second_property(bought=False), loans=[owed_at_the_start()])
    assert not config(doc).mortgage_balance
    owing = run(doc)
    assert owing[START].debt_service - clear[START].debt_service == pytest.approx(
        12_000, abs=0.01)
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        288_000, abs=0.01)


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


@pytest.mark.parametrize('kind', ['recreational', 'rental'])
def test_a_drawn_line_is_refused_and_loads_once_corrected(kind):
    """The message says to declare a mortgage with its rate and years of repayment."""
    line = owed_at_the_start(kind='heloc', balance=50_000)
    with pytest.raises(ContractAdaptationError, match='second_loan.*mortgage.*years'):
        config(_owned(kind, loan=line))
    corrected = owed_at_the_start(balance=50_000, monthly=500)
    assert run(_owned(kind, loan=corrected))[START].total_debt == pytest.approx(
        run(_owned(kind))[START].total_debt + 44_000, abs=0.01)


@pytest.mark.parametrize('kind', ['recreational', 'rental'])
def test_a_line_with_nothing_drawn_is_accepted_and_the_report_says_so(kind):
    line = owed_at_the_start(kind='heloc', balance=0)
    told = []
    for loan in (line, None):
        cfg = config(_owned(kind, loan=loan))
        told.append('line_on_another_property_is_unused' in [
            limit.id for limit in active_approximations(cfg.to_dict())])
    assert told == [True, False]
    assert run(_owned(kind, loan=line))[START].total_debt == pytest.approx(
        run(_owned(kind))[START].total_debt, abs=0.01)


def test_a_loan_on_a_property_bought_later_is_refused():
    doc = household(second_property(), loans=[home_loan(), owed_at_the_start()])
    with pytest.raises(ContractAdaptationError, match='second_loan.*purchase.financing'):
        config(doc)


def test_a_loan_whose_payments_do_not_cover_its_interest_is_refused():
    loan = {**owed_at_the_start(), 'rate': 0.05}
    with pytest.raises(ContractAdaptationError, match='12,000 a year.*15,000'):
        config(_owned(loan=loan))


def test_the_couples_loan_on_someone_elses_property_loads_once_corrected():
    """The couple really pays it, so it becomes a personal loan, as the message says."""
    loan = owed_at_the_start()
    with pytest.raises(ContractAdaptationError, match='second_loan.*personal_loan'):
        config(_owned(loan=loan, owner='ca'))
    corrected = {name: value for name, value in loan.items()
                 if name not in ('renewal_date', 'term_start_date')}
    corrected.update(kind='personal_loan', collateral=None)
    clear, owing = run(_owned(owner='ca')), run(_owned(loan=corrected, owner='ca'))
    assert owing[START].debt_service - clear[START].debt_service == pytest.approx(
        12_000, abs=0.01)
    assert owing[START].total_debt - clear[START].total_debt == pytest.approx(
        288_000, abs=0.01)


def test_a_personal_loan_secured_by_the_cottage_is_refused():
    """Only a mortgage is repaid as the cottage's own loan. The message names this one."""
    loan = {name: value for name, value in owed_at_the_start().items()
            if name not in ('renewal_date', 'term_start_date')}
    with pytest.raises(ContractAdaptationError, match="second_loan.*collateral='second'"):
        config(_owned(loan={**loan, 'kind': 'personal_loan'}))


@pytest.mark.parametrize('renewal, monthly, sold, said', [
    ('2030-09-01', 1_000, None, True),     # owed until 2050
    ('2024-09-01', 1_000, None, True),     # a date already past
    ('2040-09-01', 1_000, None, False),    # after the ten years of the projection
    ('2030-09-01', 10_000, None, False),   # repaid in 2028
    ('2030-09-01', 1_000, 2029, False),    # sold before it renews
    ('2030-09-01', 1_000, 2032, True),
], ids=['owed', 'past', 'later', 'repaid', 'sold before', 'sold after'])
def test_the_report_says_that_a_renewal_changes_nothing(renewal, monthly, sold, said):
    doc = _owned(loan={**owed_at_the_start(monthly=monthly), 'renewal_date': renewal})
    born = next(int(p['birth_date'][:4]) for p in doc['people'] if p['id'] == 'p1')
    doc['decisions']['horizon'] = {'person': 'p1', 'until_age': START + 9 - born}
    if sold is not None:
        cottage, = (prop for prop in doc['properties'] if prop['id'] == 'second')
        cottage['sale'] = {'year': sold, 'selling_costs': None}
    shown = [limit.id for limit in active_approximations(config(doc).to_dict())]
    assert ('second_mortgage_keeps_its_rate' in shown) == said
