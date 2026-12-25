"""Issue #110: a sale at a loss is recorded, whoever sells.

The borrowed portfolio's sale, the sale that pays the interest of a home-equity line and the
sale that repays a loan early share one price function, which set a loss to zero. A loss lowers
no other income. It waits for a gain, or for next year's purchases. Every amount is invented."""
import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.retirement_transition import price_sm_unwind
from countries.canada.withdrawal_tax import BracketTax, Income
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import run_invariant

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
TAX = BracketTax(2026, [{'min': 0, 'max': None, 'rate': 0.30}], 95_323)


def sell(need, value, cost, loan=0.0):
    return price_sm_unwind(need, value, cost, loan, TAX, {'primary': Income(pay=80_000), 'spouse': Income()})


def test_the_sale_of_the_issue_returns_its_loss():
    """1,000,000 of investments that cost 1,500,000. 50,000 is needed."""
    sale = sell(50_000, 1_000_000, 1_500_000)
    assert sale.gross_sold == pytest.approx(50_000)
    assert (sale.tax, sale.realized_gain) == (0, 0)
    assert sale.realized_loss == pytest.approx(25_000)


def test_a_sale_at_a_gain_or_at_cost_has_no_loss():
    assert sell(50_000, 1_000_000, 500_000).realized_loss == 0
    assert sell(50_000, 1_000_000, 1_000_000).realized_loss == 0


def test_the_three_sales_measured_on_the_issue_lose_6_797_14():
    """What each year sold is worked out from the unrealized loss that the issue gives."""
    value, unrealized, lost = 435_047.63, 200_000.0, 0.0
    for sold, left in ((4_896.64, 197_748.92), (4_927.94, 195_483.45), (4_960.83, 193_202.86)):
        lost += sell(sold, value, value + unrealized).realized_loss
        value, unrealized = value - sold, left
    assert lost == pytest.approx(6_797.14, abs=0.02)


def run(mode, *, investments=(0.0, 0.0), borrowed=None, born=1985, pay=100_000, spending=0, years=1, accounts=None, **config):
    """A Quebec couple with no return. ``investments`` and ``borrowed`` are a value and its cost."""
    built = SimulationConfig(
        projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, margin_available=0, savings_rate=0.0, children=[], time_step=mode,
        living_costs=1.0,
        family_members=[{'role': role, 'id': role, 'gross_income': pay, 'birth_year': born,
                         'retirement_age': 65, 'cpp_monthly_estimated': 0, 'rrsp_room_accumulated': 0,
                         'tfsa_room_accumulated': 0,
                         **((accounts or {}) if role == 'primary' else {})} for role in ('primary', 'spouse')],
        portfolio_data={'accounts': {'non_reg': {'balance': investments[0], 'cost_basis': investments[1]}}},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0,
                         'liquidate_to_target': borrowed is not None},
        **{'house_value': 0, 'mortgage_balance': 0, **config})
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built), use_readvanceable=borrowed is not None)
    if borrowed is not None:
        canada = simulation._state.jurisdiction_state['canada']
        canada['sm_investment_balance'], canada['sm_investment_cost_basis'] = borrowed
        canada['readvance_heloc_balance'] = 0.0
    rows = simulation.run()
    rows[-1].held = simulation._state.jurisdiction_state['canada']['superficial_loss_pending']
    return rows


def recorded_once(rows, loss):
    """The first adult's loss is held in its year, then half of it is carried forward."""
    first, second = rows[0], rows[1]
    assert first.realized_capital_loss == pytest.approx(loss)
    assert first.capital_losses_by_owner['primary']['held'] == pytest.approx(loss)
    assert first.capital_losses_by_owner.keys() == {'primary'}
    assert second.capital_losses_by_owner['primary']['allowed'] == pytest.approx(loss)
    for check in ('capital_losses_accounted', 'capital_loss_pool_conserved'):
        assert run_invariant(check, rows) == []


@MODES
def test_the_sale_of_the_borrowed_portfolio_records_its_loss_once(mode):
    """Retired, with 400,000 that cost 600,000: each dollar sold lost 50 cents."""
    rows = run(mode, borrowed=(400_000.0, 600_000.0), born=1955, spending=100_000, years=2,
               house_value=1_000_000.0)
    sold = rows[0].sm_unwind_proceeds
    assert 90_000 < sold < 150_000 and rows[0].sm_unwind_tax == 0
    recorded_once(rows, sold / 2)
    assert rows[0].sm_investment_cost_basis == pytest.approx(600_000 - 1.5 * sold)


INTEREST = dict(house_value=1_000_000.0, heloc_opening_balance=600_000.0, heloc_opening_investment_portion=0.0,
                heloc_rate=0.05, capitalize_interest=False)


@MODES
def test_the_sale_that_pays_a_lines_interest_records_its_loss_once(mode):
    """30,000 of interest, paid from 400,000 of investments that cost 600,000."""
    rows = run(mode, investments=(400_000.0, 600_000.0), years=2, **INTEREST)
    assert rows[0].non_reg_balance == pytest.approx(370_000)
    recorded_once(rows, 15_000)


@MODES
def test_both_accounts_sold_for_the_interest_record_their_own_result(mode):
    """The first account's gain doesn't hide the borrowed portfolio's loss."""
    year = run(mode, investments=(10_000.0, 0.0), borrowed=(400_000.0, 600_000.0), **INTEREST)[0]
    assert year.heloc_servicing_realized_gain == pytest.approx(10_000)
    sold = 400_000 - year.sm_investment_balance
    assert sold > 20_000
    assert year.realized_capital_loss == pytest.approx(sold / 2)


LOAN = {'id': 'loan', 'kind': 'personal_loan', 'balance': 60_000.0, 'rate': 0.0, 'payment_monthly': 0.0,
        'amortization_years': 10}
REPAY = {'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 50_000.0,
         'on': '2026-06-01', 'source': 'non_reg', 'penalty': None}


@MODES
@pytest.mark.parametrize('ordinary, borrowed', [(600_000.0, 200_000.0), (200_000.0, 600_000.0)])
def test_the_losses_reported_are_the_losses_recorded(mode, ordinary, borrowed):
    """Two accounts of 400,000, one that gained and one that lost, are both sold in the year. The
    report adds up what the sales say, and the ledger adds up what they recorded."""
    year = run(mode, investments=(400_000.0, ordinary), borrowed=(400_000.0, borrowed), born=1955,
               spending=600_000, house_value=1_000_000.0, consumer_loans=[LOAN], loan_prepayments=[REPAY])[0]
    assert year.sm_unwind_proceeds > 100_000 and year.loan_prepayment_tax + year.sm_unwind_tax > 0
    recorded = sum(losses['realized'] for losses in year.capital_losses_by_owner.values())
    assert year.realized_capital_loss == pytest.approx(recorded) and recorded > 50_000


@MODES
def test_both_accounts_can_lose_in_the_same_sale(mode):
    year = run(mode, investments=(10_000.0, 20_000.0), borrowed=(400_000.0, 600_000.0), **INTEREST)[0]
    assert year.realized_capital_loss == pytest.approx(10_000 + 20_000 / 2)
    assert [(loss['account'], round(loss['sold']), round(loss['amount'])) for loss in year.held] == [
        ('non_reg', 10_000, 10_000), ('borrowed', 20_000, 10_000)]


@MODES
def test_the_borrowed_portfolio_is_named_when_the_couple_spends_it(mode):
    year = run(mode, borrowed=(400_000.0, 600_000.0), born=1955, spending=100_000, house_value=1_000_000.0)[0]
    assert [(loss['account'], loss['sold']) for loss in year.held] == [
        ('borrowed', pytest.approx(year.sm_unwind_proceeds))]


@MODES
@pytest.mark.parametrize('sale', [dict(spending=150_000, born=1955),
                                  dict(cash_flows=[{'year': 2026, 'amount': -200_000}], pay=0)])
def test_a_loss_is_compared_with_the_investments_sold_and_not_with_the_tfsa(mode, sale):
    """A TFSA of 50,000 is sold in the same step as the investments, which cost 200,000 for 100,000."""
    year = run(mode, investments=(100_000.0, 200_000.0), accounts={'tfsa_balance': 50_000.0}, **sale)[0]
    assert year.total_tfsa == 0
    sold = 100_000 - year.non_reg_balance
    assert [(loss['account'], loss['sold'], loss['amount']) for loss in year.held] == [
        ('non_reg', pytest.approx(sold), pytest.approx(sold))]


@MODES
def test_a_loan_that_buys_what_is_then_sold_denies_nothing(mode):
    """The couple borrows to invest, then sells the whole borrowed portfolio the same year."""
    year = run(mode, borrowed=(100_000.0, 200_000.0), born=1955, spending=600_000, house_value=900_000.0,
               mortgage_balance=200_000.0, mortgage_rate=0.05, heloc_rate=0.05)[0]
    assert year.sm_readvanced > 1_000 and year.sm_investment_balance == 0
    assert year.superficial_loss_denied == 0 < year.realized_capital_loss


@MODES
def test_three_years_of_interest_lose_nothing(mode):
    """The investments measured on #110 cost 200,000 more than they're worth. The interest of
    4,896.64 is the one that its first year implies. Here it stays the same each year."""
    rows = run(mode, investments=(435_047.63, 635_047.63), years=3,
               **{**INTEREST, 'heloc_opening_balance': 4_896.64 / 0.05})
    assert rows[0].non_reg_acb - rows[0].non_reg_balance == pytest.approx(197_748.92, abs=0.01)
    left = rows[-1].non_reg_acb - rows[-1].non_reg_balance
    assert sum(row.realized_capital_loss for row in rows) == pytest.approx(200_000 - left)
    assert run_invariant('capital_losses_accounted', rows) == []


@MODES
def test_the_sale_that_repays_a_loan_records_its_loss_once(mode):
    rows = run(mode, investments=(400_000.0, 600_000.0), years=2, consumer_loans=[LOAN], loan_prepayments=[REPAY])
    recorded_once(rows, 25_000)
