"""Issue #724: selling the home repays a separate line of credit secured by it.
Issue #723: a home sale dated before the projection starts is refused.

Every expected amount is calculated by hand. See ``calculator_household``.
"""

from types import SimpleNamespace

import pytest

from calculator_household import (
    HOME, SELL, SELLING_COSTS, START, both, config, home_loan, household,
    money, net_worth, run, sell_the_home,
)
from contract_errors import ContractAdaptationError
from rule_registry import YearWorkingState
from rules_superficial_loss import apply_superficial_loss

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
LIMIT = 50_000


def credit_line(kind='line_of_credit', drawn=0, secured=True, limit=LIMIT):
    line = {'id': 'line', 'owner': both(), 'kind': kind, 'balance': money(drawn),
            'rate': 0.05, 'rate_type': 'variable', 'limit': limit,
            'collateral': 'principal_residence' if secured else None}
    if kind == 'heloc':
        line.update(readvanceable=False, capitalize_interest=False,
                    deductibility={'investment_portion': 0.0, 'personal_portion': 1.0})
    return line


def with_a_line(secured=True):
    """The household draws the whole line in 2026 to pay its bills.

    The 5% of interest is added to it every year. The accounts pay the rest.
    """
    return household(loans=[credit_line(secured=secured)])


def owed(years):
    return LIMIT * 1.05 ** years


@TIME_STEPS
def test_the_sale_repays_the_line_and_closes_it(time_step):
    kept = run(with_a_line(), time_step=time_step)
    sold = run(sell_the_home(with_a_line()), time_step=time_step)
    assert kept[START].credit_facility_balance == LIMIT
    assert kept[SELL].credit_facility_balance == pytest.approx(owed(5), abs=0.01)
    assert sold[SELL - 1].credit_facility_balance == pytest.approx(owed(4), abs=0.01)
    assert sold[SELL].principal_sale_discharged_debt == pytest.approx(owed(5), abs=0.01)
    assert sold[SELL].principal_sale_proceeds_invested == pytest.approx(
        HOME - SELLING_COSTS - owed(5), abs=0.01)
    for year in range(SELL, START + 10):
        assert sold[year].solvency_shortfall > 0, year
        assert sold[year].credit_facility_balance == 0, year
        assert sold[year].total_debt == 0, year


def test_a_line_not_secured_by_the_home_stays_owed():
    sold = run(sell_the_home(with_a_line(secured=False)))
    for year in range(START, START + 10):
        assert sold[year].credit_facility_balance == pytest.approx(
            owed(year - START), abs=0.01), year
    assert sold[SELL].principal_sale_discharged_debt == 0


def test_a_line_not_secured_by_the_home_can_still_be_drawn():
    def doc():
        d = household(loans=[credit_line(secured=False, limit=130_000)])
        d['household_budget']['annual_living_costs'] = 160_000
        return d
    kept, sold = run(doc()), run(sell_the_home(doc()))
    for year in range(START, START + 10):
        assert sold[year].credit_facility_balance == kept[year].credit_facility_balance, year
        if year > START:  # more than the interest: the line is drawn again
            assert (sold[year].credit_facility_balance
                    > 1.05 * sold[year - 1].credit_facility_balance + 1), year


@TIME_STEPS
def test_a_sale_that_brings_less_than_the_line_owes(time_step):
    """What is missing is a bill of the year (#645)."""
    costs = 640_000
    doc = sell_the_home(with_a_line())
    next(p for p in doc['properties'] if p['kind'] == 'principal')['sale']['selling_costs'] = costs
    kept = run(with_a_line(), time_step=time_step)
    sold = run(doc, time_step=time_step)
    assert sold[SELL].principal_sale_proceeds_invested == 0
    assert sold[SELL].sale_bill == pytest.approx(owed(5) - (HOME - costs), abs=0.01)
    assert sold[SELL].total_debt == 0
    assert net_worth(sold[SELL]) - net_worth(kept[SELL]) == pytest.approx(HOME - costs, abs=0.01)


@TIME_STEPS
def test_the_sale_adds_the_home_less_the_costs(time_step):
    """Net worth doesn't count the home until it is sold. It has no gain to tax."""
    kept = run(with_a_line(), time_step=time_step)
    sold = run(sell_the_home(with_a_line()), time_step=time_step)
    assert net_worth(sold[SELL]) - net_worth(kept[SELL]) == pytest.approx(
        HOME - SELLING_COSTS, abs=0.01)


@TIME_STEPS
def test_a_sale_that_brings_less_than_the_mortgage(time_step):
    """There is no line here. The run stopped with an error in the year of the sale."""
    costs = 640_000
    doc = sell_the_home(household(loans=[home_loan()]))
    next(p for p in doc['properties'] if p['kind'] == 'principal')['sale']['selling_costs'] = costs
    kept = run(household(loans=[home_loan()]), time_step=time_step)[SELL]
    sold = run(doc, time_step=time_step)[SELL]
    assert kept.mortgage_balance > HOME - costs
    assert sold.principal_sale_proceeds_invested == 0
    assert sold.sale_bill == pytest.approx(kept.mortgage_balance - (HOME - costs), abs=0.01)
    assert sold.total_debt == 0
    assert net_worth(sold) - net_worth(kept) == pytest.approx(HOME - costs, abs=0.01)


@TIME_STEPS
def test_a_sale_that_costs_more_than_it_brings_is_not_a_purchase(time_step):
    """The investments lose a third of what they cost, and pay part of the bills.

    Nothing is bought, so no loss is denied. Each year's loss waits a year.
    """
    doc = sell_the_home(household(loans=[home_loan()]))
    next(p for p in doc['properties'] if p['kind'] == 'principal')['sale']['selling_costs'] = 640_000
    for account in doc['accounts']:
        account['balance'] = money(0 if account['kind'] == 'tfsa' else 600_000)
        if account['kind'] == 'non_reg':
            account['acb'] = 900_000
    results = run(doc, time_step=time_step)
    before, sold = results[SELL - 1], results[SELL]
    assert sold.principal_sale_proceeds_invested == 0 and sold.sale_bill > 0
    assert before.superficial_loss_pended > 0 and sold.superficial_loss_pended > 0
    assert sold.superficial_loss_denied == 0
    assert sold.superficial_loss_released == before.superficial_loss_pended
    assert results[SELL + 1].superficial_loss_released == sold.superficial_loss_pended


def test_a_contribution_smaller_than_the_missing_money_is_still_a_purchase():
    """The loss of 20,000 and the 7,000 from the year before are both denied.

    That is a known limit of the rule: only the part bought back should be
    denied, not all of it (see the comments of #141).
    """
    ws = YearWorkingState(non_reg_alloc=10_000, principal_sale_proceeds_invested=-30_000,
                          solvency_realized_gain=-20_000)
    ws.opening_superficial_loss_pending = [{'amount': 7_000, 'year': SELL - 1}]
    apply_superficial_loss(ws, SimpleNamespace(
        config=config(household()), calendar_year=SELL))
    assert ws.superficial_loss_denied == 27_000


@pytest.mark.parametrize('loans', [
    [], [home_loan()], [credit_line('heloc', drawn=40_000)]],
    ids=['paid off', 'mortgage', 'drawn line'])
def test_a_home_sold_before_the_projection_is_refused(loans):
    doc = sell_the_home(household(loans=loans))
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home['sale'] = {'year': START - 1, 'selling_costs': SELLING_COSTS}
    with pytest.raises(ContractAdaptationError, match=f'sold in {START - 1}.*starts in {START}'):
        config(doc)
    home['sale'] = {'date': f'{START - 1}-10-01', 'selling_costs': SELLING_COSTS}
    with pytest.raises(ContractAdaptationError, match=f'sold in {START - 1}'):
        config(doc)


def test_a_home_sold_in_the_first_year_is_accepted():
    doc = sell_the_home(household())
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home['sale']['year'] = START
    assert run(doc)[START].principal_sale_proceeds_invested == HOME - SELLING_COSTS
