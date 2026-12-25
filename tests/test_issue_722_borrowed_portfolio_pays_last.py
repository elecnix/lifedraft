"""Issue #722: the yearly cash check sells the investments of a Smith Manoeuvre last,
repays their loan in proportion, and counts what is left after tax.

Every test runs the engine, but for the last three.
"""

import contextlib
import io

import pytest

import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
from liquidation_waterfall import WaterfallResult, summarize_solvency
from output_plugins import _print_solvency_report
from rule_registry import RULES, YearWorkingState
from rules_solvency import _then_sell_borrowed_portfolio
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_710_wire_amt import _amt_ctx

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _run(portfolio=0.0, cost=0.0, loan=0.0, *, time_step='yearly', years=1, pay=60_000,
         budget=50_000, tfsa=0.0, mortgage=0.0, retired=False, retirement=None):
    member = {'role': 'primary', 'id': 'primary', 'gross_income': pay,
              'birth_year': 1950 if retired else 1986, 'retirement_age': 65,
              'cpp_monthly_estimated': 0, 'tfsa_balance': tfsa}
    config = SimulationConfig(
        projection_years=years, start_year=2026, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, province='quebec',
        house_value=1_000_000, mortgage_balance=mortgage, mortgage_rate=0.05,
        amortization_years=25, margin_available=0, children=[], living_costs=budget,
        time_step=time_step, savings_rate=0.0, family_members=[member],
        portfolio_data={'non_registered_balance': 0.0},
        retirement_data={'spending_target': budget, **(retirement or {})})
    sim = FamilySimulation(config, use_readvanceable=True, deduct_later=False)
    canada = sim._state.jurisdiction_state['canada']
    canada['sm_investment_balance'] = portfolio
    canada['sm_investment_cost_basis'] = cost
    canada['readvance_heloc_balance'] = loan
    return sim.run()


def _sale(result):
    sales = [e for e in result.forced_liquidation_events
             if e['source'] == 'borrowed_portfolio']
    assert len(sales) <= 1
    return sales[0] if sales else None


@TIME_STEPS
def test_the_sale_pays_the_bill_its_share_of_the_loan_and_the_tax(time_step):
    year = _run(200_000.0, 150_000.0, 150_000.0, time_step=time_step)[0]
    sale = _sale(year)
    bill = year.solvency_shortfall
    assert bill > 1_000
    assert not year.ruined and year.solvency_covered == pytest.approx(bill)
    # A quarter of what is sold is gain, three quarters repay the loan.
    sold = sale['gross_drawn']
    assert sale['realized_gain'] == pytest.approx(sold / 4)
    assert sale['loan_repaid'] == pytest.approx(sold * 3 / 4)
    assert 0 < sale['tax'] < sold / 4 * 0.5 * 0.5331
    assert sold == pytest.approx(bill + sale['loan_repaid'] + sale['tax'], abs=0.01)
    assert year.sm_investment_balance == pytest.approx(200_000 - sold)
    assert year.sm_heloc_balance == pytest.approx(150_000 - sale['loan_repaid'])
    # The loan and the cost stay in the same proportion to what is left.
    assert year.sm_heloc_balance / year.sm_investment_balance == pytest.approx(0.75)
    assert year.sm_investment_cost_basis / year.sm_investment_balance == pytest.approx(0.75)
    assert year.realized_capital_gains == pytest.approx(sold / 4)


@TIME_STEPS
@pytest.mark.parametrize('cost', [100_000.0, 150_000.0, 260_000.0])
@pytest.mark.parametrize('loan', [0.0, 60_000.0, 150_000.0, 199_000.0, 200_000.0, 260_000.0])
def test_no_money_appears_or_is_lost(loan, cost, time_step):
    opening = 200_000.0 - loan
    for year in _run(200_000.0, cost, loan, time_step=time_step, years=3, budget=75_000):
        sale = _sale(year)
        closing = year.sm_investment_balance - year.sm_heloc_balance
        paid = tax = 0.0
        if sale:
            assert 0 < sale['net_proceeds'] <= year.solvency_shortfall + 0.01
            assert 0 <= sale['loan_repaid'] <= loan
            assert sale['gross_drawn'] == pytest.approx(
                sale['net_proceeds'] + sale['loan_repaid'] + sale['tax'], abs=0.01)
            loan -= sale['loan_repaid']
            paid, tax = sale['net_proceeds'], sale['tax']
        # What the household owns, less what it owes, falls by the bill and the tax.
        assert opening - closing == pytest.approx(paid + tax, abs=0.02)
        assert year.sm_heloc_balance == pytest.approx(loan, abs=0.01)
        assert year.ruined == (year.solvency_shortfall - year.solvency_covered > 1.0)
        opening = closing


@TIME_STEPS
@pytest.mark.parametrize('loan', [200_000.0, 240_000.0])
def test_a_portfolio_that_only_repays_its_loan_isnt_sold(loan, time_step):
    year = _run(200_000.0, 200_000.0, loan, time_step=time_step)[0]
    assert year.ruined
    assert _sale(year) is None
    assert year.sm_investment_balance == 200_000.0
    assert year.sm_heloc_balance == loan


@TIME_STEPS
def test_the_household_of_the_issue_is_still_out_of_money(time_step):
    """It borrows all that it invests, so a sale would free nothing. The report says that
    it keeps borrowing, with each year's amount."""
    results = _run(time_step=time_step, years=3, budget=30_000, mortgage=300_000.0)
    assert all(r.ruined and _sale(r) is None for r in results)
    borrowed = summarize_solvency(results)['borrowed_to_invest_while_unpaid']
    assert [row['year'] for row in borrowed] == [1, 2, 3]
    assert [row['amount'] for row in borrowed] == [
        pytest.approx(r.sm_readvanced) for r in results]
    assert borrowed[0]['amount'] > 6_000


def test_a_household_that_pays_its_bills_gets_no_such_sentence():
    results = _run(time_step='yearly', years=3, budget=10_000, mortgage=300_000.0)
    assert results[0].sm_readvanced > 0 and not results[0].ruined
    assert summarize_solvency(results)['borrowed_to_invest_while_unpaid'] == []


@TIME_STEPS
def test_other_savings_pay_first(time_step):
    rich = _run(200_000.0, 150_000.0, 150_000.0, tfsa=100_000.0, time_step=time_step)[0]
    assert not rich.ruined and _sale(rich) is None
    poor = _run(200_000.0, 150_000.0, 150_000.0, tfsa=1_000.0, time_step=time_step)[0]
    assert [e['source'] for e in poor.forced_liquidation_events] == [
        'tfsa', 'borrowed_portfolio']
    assert not poor.ruined


@TIME_STEPS
def test_what_is_still_missing_after_the_whole_sale_is_reported(time_step):
    year = _run(20_000.0, 20_000.0, 19_000.0, budget=60_000, time_step=time_step)[0]
    assert _sale(year)['net_proceeds'] == pytest.approx(1_000)
    assert year.sm_investment_balance == pytest.approx(0) == year.sm_heloc_balance
    assert year.ruined
    assert year.solvency_covered == pytest.approx(1_000)


@TIME_STEPS
def test_the_tax_climbs_the_brackets(time_step):
    """No loan and all gain: a large sale is taxed at more than the rate of the first
    dollar, and at less than the top rate."""
    rates = []
    for budget in (50_000, 300_000):
        sale = _sale(_run(900_000.0, 0.0, 0.0, budget=budget, time_step=time_step)[0])
        rates.append(sale['tax'] / (sale['gross_drawn'] / 2))
    assert 0.25 < rates[0] < rates[1] < 0.5331


@TIME_STEPS
def test_a_sale_at_a_loss_is_reported_as_a_loss(time_step):
    year = _run(200_000.0, 250_000.0, 100_000.0, time_step=time_step)[0]
    sale = _sale(year)
    assert sale['tax'] == 0.0
    assert sale['realized_gain'] == pytest.approx(-sale['gross_drawn'] / 4)
    assert year.forced_liquidation_realized_loss == pytest.approx(sale['realized_gain'])
    assert not year.ruined


@TIME_STEPS
def test_selling_part_when_selling_everything_brings_in_less(time_step):
    """The loan is above the cost, so the tax on the last dollars takes more than they
    leave. Selling everything leaves less than the bill; selling part of it pays."""
    year = _run(800_000.0, 0.0, 632_000.0, budget=47_000, time_step=time_step)[0]
    sale = _sale(year)
    assert not year.ruined
    assert sale['gross_drawn'] < 100_000


@TIME_STEPS
def test_a_household_that_spends_everything_doesnt_sell_twice(time_step):
    """`sm_unwind` sells first, for the spending target. The check then sells only for
    the other bills, here a mortgage."""
    year = _run(400_000.0, 200_000.0, 100_000.0, pay=0, retired=True, mortgage=100_000.0,
                time_step=time_step, retirement={'liquidate_to_target': True})[0]
    sale = _sale(year)
    assert year.sm_unwind_proceeds > 0 and sale['gross_drawn'] > 0
    assert year.sm_investment_balance == pytest.approx(
        400_000 + year.sm_readvanced - year.sm_unwind_proceeds - sale['gross_drawn'])
    assert year.sm_heloc_balance == pytest.approx(
        100_000 + year.sm_readvanced - year.sm_unwind_heloc_repaid - sale['loan_repaid'])
    assert not year.ruined


def test_the_report_names_the_sale_the_loan_and_the_borrowing():
    def report(results):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            _print_solvency_report([{'label': 'plan', 'solvency': summarize_solvency(results)}])
        return out.getvalue()

    sold = _run(200_000.0, 150_000.0, 150_000.0)
    text = report(sold)
    assert 'Investments bought with borrowed money' in text
    assert f"${_sale(sold[0])['loan_repaid']:,.0f} of that repaid the loan" in text
    unpaid = _run(years=2, budget=30_000, mortgage=300_000.0)
    text = report(unpaid)
    for r in unpaid:
        assert (f"Year {r.year}: borrowed ${r.sm_readvanced:,.0f} more to invest while "
                f"bills went unpaid.") in text


def test_a_gain_without_tax_brackets_is_refused():
    ws = YearWorkingState(year=0)
    ws.new_sm_investment, ws.new_sm_cost_basis = 50_000.0, 20_000.0
    with pytest.raises(ValueError, match='year_brackets'):
        _then_sell_borrowed_portfolio(
            ws, _amt_ctx(year_brackets=None),
            WaterfallResult(1_000.0, (), 0.0, 1_000.0, True))


def _superficial_loss(*, portfolio, non_reg):
    ws = YearWorkingState(year=0)
    ws.solvency_realized_gain = -1_000.0
    ws.sm_readvanced = 5_000.0
    ws.new_sm_investment, ws.new_sm_cost_basis = portfolio, portfolio
    ws.new_nonreg_bal = ws.new_nonreg_acb = non_reg
    RULES['superficial_loss'](ws, _amt_ctx())
    return ws


def test_a_denied_loss_raises_the_cost_of_the_account_that_is_left():
    """The check empties the non-registered account before it sells this portfolio."""
    ws = _superficial_loss(portfolio=50_000.0, non_reg=0.0)
    assert ws.superficial_loss_denied == 1_000.0
    assert (ws.new_sm_cost_basis, ws.new_nonreg_acb) == (51_000.0, 0.0)
    ws = _superficial_loss(portfolio=50_000.0, non_reg=20_000.0)
    assert (ws.new_sm_cost_basis, ws.new_nonreg_acb) == (50_000.0, 21_000.0)


def test_a_loss_isnt_denied_for_investments_that_were_sold_too():
    ws = _superficial_loss(portfolio=0.0, non_reg=0.0)
    assert ws.superficial_loss_denied == 0.0
    assert ws.new_nonreg_acb == 0.0
