"""Issues #667 and #663: a rental or a cottage that is bought, kept, then sold.

Buying costs 10,000 and selling costs 20,000. Nothing grows, so net worth can
only fall by those amounts and by the tax on a gain. Every expected amount is
calculated by hand. See ``calculator_household`` and ``second_property_household``.
"""

import pytest

import sweep
from calculator_household import (
    SELL, SELLING_COSTS, START, accounts, both, config, home_loan, household, money,
    net_worth, run, sell_the_home,
)
from contract_errors import ContractAdaptationError
from liquidation_waterfall import summarize_solvency
from objective import compute_after_tax_estate
from second_property_household import (
    BUY, CLOSING_COSTS, LOAN, RENT, RENTAL_EXPENSES, VALUE, owed_at_the_start,
    second_property,
)
from simulation import FamilySimulation

AFTER = range(SELL + 1, START + 10)
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
LOANS = pytest.mark.parametrize('loan', [None, LOAN], ids=['cash', 'mortgage'])
YEARLY_PAYMENT = 12_000  # 300,000 over 25 years at 0%


def difference(bought, never, figure):
    return {year: round(figure(bought[year]) - figure(never[year]), 2) for year in bought}


@TIME_STEPS
@LOANS
def test_net_worth_only_falls_by_the_costs(loan, time_step):
    never = run(household(), time_step=time_step)
    sold = run(household(second_property(loan=loan, sold=True)), time_step=time_step)
    expected = {year: 0 if year < BUY else -CLOSING_COSTS if year < SELL
                else -CLOSING_COSTS - SELLING_COSTS for year in sold}
    assert difference(sold, never, net_worth) == expected


@LOANS
def test_the_accounts_pay_the_down_payment_the_costs_and_the_payments(loan):
    never, kept = run(household()), run(household(second_property(loan=loan)))
    down, payment = (VALUE, 0) if loan is None else (100_000, YEARLY_PAYMENT)
    assert difference(kept, never, accounts) == {
        year: 0 if year < BUY else -(down + CLOSING_COSTS + payment * (year - BUY + 1))
        for year in kept}


def test_the_property_counts_in_full_and_its_loan_apart():
    """A loan repaid in five years: 60,000 a year, from 2028 to 2032."""
    kept = run(household(second_property(loan=LOAN, years=5)))
    for year, balance in {2027: 0, 2028: 240_000, 2029: 180_000, 2030: 120_000,
                          2031: 60_000, 2032: 0, 2033: 0}.items():
        assert kept[year].total_debt == pytest.approx(balance, abs=0.01), year
        assert kept[year].total_assets - accounts(kept[year]) == pytest.approx(
            VALUE if year >= BUY else 0, abs=0.01), year


@pytest.mark.parametrize('sold', [False, True], ids=['kept', 'sold'])
def test_the_state_and_the_yearly_result_agree(sold):
    doc = household(second_property(loan=LOAN, sold=sold))
    for years in range(1, SELL - START + 3):
        simulation = FamilySimulation(config(doc, years))
        last, summary = simulation.run()[-1], simulation.summary()
        assert summary['total_debt'] == pytest.approx(last.total_debt, abs=0.01), years
        assert summary['net_assets'] == pytest.approx(net_worth(last), abs=0.01), years


@TIME_STEPS
def test_the_sale_repays_the_balance_of_that_year(time_step):
    """Four payments of 12,000 leave 252,000. The sale brings the other 128,000."""
    kept = run(household(second_property(loan=LOAN)), time_step=time_step)
    sold = run(household(second_property(loan=LOAN, sold=True)), time_step=time_step)
    balance = LOAN - 4 * YEARLY_PAYMENT
    assert VALUE - SELLING_COSTS - balance == 128_000
    assert kept[SELL].total_debt == pytest.approx(balance, abs=0.01)
    assert sold[SELL].sale_proceeds_invested == pytest.approx(128_000, abs=0.01)
    assert sold[SELL].debt_service == pytest.approx(YEARLY_PAYMENT, abs=0.01)
    for year in (SELL, *AFTER):
        assert sold[year].total_debt == 0, year
    for year in AFTER:
        assert sold[year].debt_service == 0, year


@TIME_STEPS
def test_the_rent_stops_after_the_year_of_the_sale(time_step):
    never = run(household(), time_step=time_step)
    kept = run(household(second_property('rental', loan=LOAN, rate=0.05)),
               time_step=time_step)
    sold = run(household(second_property('rental', loan=LOAN, rate=0.05, sold=True)),
               time_step=time_step)
    assert kept[SELL].after_tax_income > never[SELL].after_tax_income + 1_000
    for year in range(START, SELL + 1):
        assert sold[year].after_tax_income == kept[year].after_tax_income, year
    for year in AFTER:
        assert sold[year].after_tax_income == never[year].after_tax_income, year


def test_the_yearly_costs_stop_after_the_year_of_the_sale():
    """6,000 a year from 2028 to 2031 is 24,000."""
    never = run(household())
    sold = run(household(second_property(sold=True, yearly_costs=6_000)))
    assert difference(sold, never, net_worth) == {
        year: 0 if year < BUY else -CLOSING_COSTS - 6_000 * (year - BUY + 1) if year < SELL
        else -CLOSING_COSTS - SELLING_COSTS - 24_000 for year in sold}


@TIME_STEPS
def test_a_short_term_rental_is_reported_only_while_it_is_owned(time_step):
    rental = second_property('rental', sold=True)
    rental['rental']['short_term'] = {'jurisdiction': 'sherbrooke',
                                      'citq_registered': True}
    for year, result in run(household(rental), time_step=time_step).items():
        owned = BUY <= year <= SELL
        assert result.str_business_income == (RENT - RENTAL_EXPENSES if owned else 0), year


def test_claimed_depreciation_is_taxed_once_in_the_year_of_the_sale():
    """4% a year of 200,000 for five years is 36,925.46, taxed as income.

    There is no other gain. Nothing is claimed in the year of the sale or later
    (elecnix/lifedraft#759): "You cannot claim CCA when the amount in column 7 is"
    negative, or positive with no property left in the class.
    https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/t4036/rental-income.html

    Each adult adds 18,462.73 to 128,500 and to 107,500: the salary, half of the
    rent, and the 500 of interest that the first pays the second. The rates are those of
    ``test_issue_663_rental_interest_once``, with 25.75% in Quebec above 132,245.
    """
    rental = second_property('rental', bought=False, sold=True)
    rental['rental']['cca'] = {'capital_cost': 200_000, 'opening_ucc': 200_000,
                               'rate': 0.04}
    sold = run(household(rental))
    claimed = sum(sold[year].cca_claimed for year in range(START, SELL))
    assert claimed == pytest.approx(200_000 * (1 - 0.96 ** 5), abs=0.01)
    first, second = 128_500 + claimed / 2, 107_500 + claimed / 2
    federal = (1 - 0.165) * (0.26 * (first - 128_500) + 0.205 * (117_045 - 107_500)
                             + 0.26 * (second - 117_045))
    quebec = (0.24 * (132_245 - 128_500) + 0.2575 * (first - 132_245)
              + 0.19 * (108_680 - 107_500) + 0.24 * (second - 108_680))
    # The engine's combined rates are rounded to four decimals.
    assert sold[SELL].sale_disposition_tax == pytest.approx(federal + quebec, abs=0.5)
    assert sold[SELL].cca_claimed == 0
    for year in AFTER:
        assert sold[year].sale_disposition_tax == sold[year].cca_claimed == 0, year


@TIME_STEPS
def test_the_year_of_the_sale_is_taxed_as_without_depreciation(time_step):
    def income_in_2031(**cca):
        rental = second_property('rental', bought=False, sold=True)
        rental['rental'].update(cca)
        return run(household(rental), time_step=time_step)[SELL].after_tax_income
    claimed = {'capital_cost': 200_000, 'opening_ucc': 200_000, 'rate': 0.04}
    assert income_in_2031(cca=claimed) == pytest.approx(income_in_2031(), abs=0.01)


def test_a_debt_owed_at_the_start_is_repaid_by_the_sale():
    """The engine doesn't repay such a loan yet (#661), so all of it is owed."""
    without = run(household(loans=[home_loan()]))
    sold = run(household(second_property(bought=False, sold=True),
                         loans=[home_loan(), owed_at_the_start()]))
    assert accounts(sold[SELL]) - accounts(without[SELL]) == pytest.approx(
        VALUE - SELLING_COSTS - LOAN, abs=0.01)


def test_the_gain_is_taxed_once_when_the_value_grows():
    """400,000 growing by 10% a year for three years is 532,400."""
    cottage = second_property(loan=LOAN, sold=True)
    cottage['appreciation_rate'] = 0.10
    sold = run(household(cottage))[SELL]
    assert sold.realized_capital_gains == pytest.approx(132_400, abs=0.01)
    assert 20_000 < sold.sale_disposition_tax < 132_400 / 2 * 0.5331
    never = run(household())[SELL]
    assert net_worth(sold) - net_worth(never) == pytest.approx(
        132_400 - CLOSING_COSTS - SELLING_COSTS - sold.sale_disposition_tax, abs=0.01)


@TIME_STEPS
def test_the_accounts_pay_what_the_price_does_not_cover(time_step):
    """A loan of 400,000 leaves 336,000 after four payments of 16,000.

    With 90,000 of selling costs, that is 26,000 more than the price.
    """
    kept = run(household(second_property(loan=VALUE)), time_step=time_step)
    sold = run(household(second_property(loan=VALUE, sold=True, selling_costs=90_000)),
               time_step=time_step)
    assert sold[SELL].total_debt == 0
    assert sold[SELL].sale_proceeds_invested == pytest.approx(-26_000, abs=0.01)
    assert accounts(kept[SELL]) - accounts(sold[SELL]) == pytest.approx(26_000, abs=0.01)
    assert min(r.non_reg_balance for r in sold.values()) >= 0


@TIME_STEPS
def test_the_missing_money_is_charged_to_a_household_without_a_budget(time_step):
    """The yearly cash check runs in the year of the sale because of this bill.

    Income pays part of the 326,000, and the accounts pay the rest.
    """
    def result(**sale):
        doc = household(second_property(loan=VALUE, **sale))
        del doc['household_budget']
        return run(doc, time_step=time_step)
    kept, sold = result(), result(sold=True, selling_costs=390_000)
    assert sold[SELL].sale_proceeds_invested == pytest.approx(-326_000, abs=0.01)
    assert not kept[SELL].solvency_engaged and sold[SELL].solvency_engaged
    assert 100_000 < sold[SELL].solvency_shortfall < 326_000
    assert accounts(kept[SELL]) - accounts(sold[SELL]) == pytest.approx(
        sold[SELL].solvency_shortfall, abs=0.01)
    assert not sold[SELL].ruined
    assert 'annual_living_costs' in summarize_solvency(
        list(sold.values()))['unchecked_reason']
    assert min(r.non_reg_balance for r in sold.values()) >= 0


def cottage_line():
    return {'id': 'line', 'owner': both(), 'kind': 'line_of_credit', 'balance': money(0),
            'rate': 0.05, 'rate_type': 'variable', 'limit': 50_000, 'collateral': 'second'}


@TIME_STEPS
def test_the_sale_repays_the_line_of_credit_the_cottage_secures(time_step):
    """The household draws all of it in 2026, and 5% is added for five years."""
    owed = 50_000 * 1.05 ** 5
    results = [run(household(second_property(bought=False, sold=sold),
                             loans=[cottage_line()]), time_step=time_step)
               for sold in (False, True)]
    kept, sold = results
    assert kept[SELL].credit_facility_balance == pytest.approx(owed, abs=0.01)
    assert sold[SELL].sale_proceeds_invested == pytest.approx(
        VALUE - SELLING_COSTS - owed, abs=0.01)
    assert net_worth(sold[SELL]) - net_worth(kept[SELL]) == pytest.approx(
        -SELLING_COSTS, abs=0.01)
    for year in (SELL, *AFTER):
        assert sold[year].solvency_shortfall > 0, year
        assert sold[year].credit_facility_balance == 0, year


@LOANS
def test_heirs_receive_the_property_less_its_loan(loan):
    """It is still owned at the end. There is no gain and the TFSA is tax-free."""
    def estate(*properties):
        cfg = config(household(*properties))
        return compute_after_tax_estate(FamilySimulation(cfg).run(), cfg.to_dict())
    without, with_it = estate(), estate(second_property(loan=loan))
    assert with_it.net_estate - without.net_estate == pytest.approx(
        -CLOSING_COSTS, abs=0.01)


@pytest.mark.parametrize('when', [{'year': START - 1}, {'date': f'{START - 1}-10-01'}])
def test_a_property_sold_before_the_projection_is_refused(when):
    cottage = second_property(bought=False, sold=True)
    cottage['sale'] = {**when, 'selling_costs': SELLING_COSTS}
    with pytest.raises(ContractAdaptationError, match=f'{START - 1}.*starts in {START}'):
        config(household(cottage))


def test_a_property_sold_before_it_is_bought_is_refused():
    cottage = second_property(sold=True)
    cottage['sale']['year'] = BUY - 1
    with pytest.raises(ContractAdaptationError, match=f'{BUY - 1}.*bought in {BUY}'):
        config(household(cottage))


@pytest.mark.parametrize('when', [{'year': START - 1}, {'date': f'{START - 1}-10-01'}])
def test_a_property_bought_before_the_projection_is_refused(when):
    """Its down payment would never leave, and its loan would end too early."""
    cottage = second_property(loan=LOAN)
    del cottage['purchase']['date']
    cottage['purchase'].update(when)
    with pytest.raises(ContractAdaptationError,
                       match=f"{START - 1}.*starts in {START}.*remove `purchase`.*"
                             "`acb`.*`liabilities`, with 'second' as its collateral"):
        config(household(cottage))


@TIME_STEPS
def test_the_document_corrected_as_the_message_says_is_an_owned_property(time_step):
    """Bought in 2025. It counts for 400,000 less the 288,000 still owed."""
    cottage = second_property(loan=LOAN)
    cottage['purchase']['date'] = f'{START - 1}-06-30'
    with pytest.raises(ContractAdaptationError):
        config(household(cottage, loans=[home_loan()]))
    del cottage['purchase']
    corrected = run(household(cottage, loans=[home_loan(), owed_at_the_start(288_000)]),
                    time_step=time_step)
    owned = run(household(second_property(bought=False),
                          loans=[home_loan(), owed_at_the_start(288_000)]),
                time_step=time_step)
    without = run(household(loans=[home_loan()]), time_step=time_step)
    assert corrected == owned
    assert difference(corrected, without, net_worth) == dict.fromkeys(owned, 112_000)


def test_a_property_bought_and_sold_in_the_first_year_is_accepted():
    """Its costs are the 10,000 and the 20,000. The loan's 12,000 is repaid."""
    cottage = second_property(loan=LOAN, sold=True)
    cottage['purchase']['date'], cottage['sale']['year'] = f'{START}-01-15', START
    never, sold = run(household()), run(household(cottage))
    assert difference(sold, never, net_worth) == dict.fromkeys(
        sold, -CLOSING_COSTS - SELLING_COSTS)


@TIME_STEPS
@pytest.mark.parametrize('order', [1, -1])
def test_two_sales_in_one_year_are_added_together(order, time_step):
    """One brings 380,000. The other costs 100,000 more than it brings."""
    first = second_property(bought=False, sold=True)
    second = {**second_property(bought=False, sold=True, selling_costs=500_000),
              'id': 'third'}
    sold = run(household(*[first, second][::order]), time_step=time_step)[SELL]
    assert sold.sale_proceeds_invested == pytest.approx(280_000, abs=0.01)


def test_costs_in_percent_follow_the_value_since_the_purchase():
    """1% of 400,000 in 2028, then of 440,000 and 484,000."""
    cottage = second_property()
    cottage.update(appreciation_rate=0.10, carrying_costs={
        'annual_amount': None, 'fraction_of_value': 0.01})
    never, kept = run(household()), run(household(cottage))
    paid = [round(kept[year].solvency_spending_outflow
                  - never[year].solvency_spending_outflow, 2) for year in range(2029, 2031)]
    assert paid == [4_400, 4_840]


def test_a_partly_owned_property_counts_its_share_of_the_debt():
    """Half of 400,000 and half of the 288,000 left after a year. Someone else owns
    the other half and owes the other half."""
    half = {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'ca', 'pct': 0.5}]}
    cottage = second_property(bought=False, owner=half)
    clear = run(household(cottage))[START]
    owing = run(household(cottage, loans=[owed_at_the_start(owner=half)]))[START]
    assert owing.total_assets - accounts(owing) == pytest.approx(200_000, abs=0.01)
    assert owing.total_debt - clear.total_debt == pytest.approx(144_000, abs=0.01)


def test_a_loan_larger_than_the_price_is_refused():
    with pytest.raises(ContractAdaptationError, match='400,000.*400,001'):
        config(household(second_property(loan=VALUE + 1)))


def swept(purchase_years, sale_years, monkeypatch):
    """The household's document, with an optimizer that returns one fixed plan."""
    monkeypatch.setattr(sweep, 'run_optimization', lambda internal, **_: [{
        'strategy': 'plan', 'drawdown_order_id': 'configured', 'draw_fraction': 0.0,
        'objective_score': 1.0, 'after_tax_estate': 1.0}])
    cottage = second_property(sold=True)
    cottage['purchase'] = {'year': purchase_years[0], 'closing_costs': 0}
    doc = household(cottage)
    index = len(doc['properties']) - 1
    bought, sold = f'properties.{index}.purchase.year', f'properties.{index}.sale.year'
    doc['sensitivity'] = {'presets': {}, 'sweeps': {sold: sale_years}, 'grids': [
        {'axes': [bought, sold], 'values': [purchase_years, sale_years]}]}
    return doc, bought, sold


def test_a_sweep_skips_only_the_impossible_dates_and_says_so(monkeypatch):
    doc, _, sold = swept([2028], [2027, 2028, 2031], monkeypatch)
    rows = sweep.run_sweeps(doc)[sold]
    assert [row['plan_present'] for row in rows] == [False, True, True]
    text = sweep.format_sweep_table(sold, rows)
    assert "these dates can't happen" in text
    assert text.count('is sold in') == 1
    assert '2,027: ' in text and 'is sold in 2027, but it is bought in 2028' in text


def test_a_grid_skips_only_the_impossible_dates_and_says_so(monkeypatch):
    doc, bought, sold = swept([2028, 2030], [2029, 2031], monkeypatch)
    entry = sweep.run_grids(doc)[0]
    assert [(row['cell'][bought], row['cell'][sold]) for row in entry['rows']
            if not row['plan_present']] == [(2030, 2029)]
    text = sweep.format_grid(entry)
    assert text.count('is sold in') == 1
    assert 'is sold in 2029, but it is bought in 2030' in text


def test_a_sweep_skips_a_home_sold_before_the_projection(monkeypatch):
    doc, *_ = swept([2028], [2031], monkeypatch)
    doc['properties'].pop()
    index = next(i for i, p in enumerate(doc['properties']) if p['kind'] == 'principal')
    sell_the_home(doc)
    axis = f'properties.{index}.sale.year'
    doc['sensitivity'] = {'presets': {}, 'sweeps': {axis: [START - 1, SELL]}, 'grids': []}
    rows = sweep.run_sweeps(doc)[axis]
    assert [row['plan_present'] for row in rows] == [False, True]
    assert 'before the projection' in sweep.format_sweep_table(axis, rows)


def test_a_sweep_with_possible_dates_mentions_none(monkeypatch):
    doc, _, sold = swept([2028], [2029, 2031], monkeypatch)
    rows = sweep.run_sweeps(doc)[sold]
    assert "can't happen" not in sweep.format_sweep_table(sold, rows)


def test_a_sweep_still_stops_on_any_other_refusal(monkeypatch):
    doc, _, _ = swept([2028], [2031], monkeypatch)
    index = len(doc['properties']) - 1
    doc['properties'][index] = second_property(loan=LOAN)
    axis = f'properties.{index}.purchase.financing.mortgage_amount'
    doc['sensitivity'] = {'presets': {}, 'sweeps': {axis: [LOAN, VALUE + 1]}, 'grids': []}
    with pytest.raises(ContractAdaptationError, match="can't borrow more"):
        sweep.run_sweeps(doc)


@TIME_STEPS
@pytest.mark.parametrize('costs, bought', [(300_000, 100_000), (400_001, -1)])
def test_the_money_invested_after_a_sale_is_a_purchase(costs, bought, time_step):
    """Issue #754: buying investments in the year of a loss denies that loss.

    The investments are worth a third less than they cost, and pay part of the
    bills every year. A sale that costs more than it brings buys nothing.
    """
    doc = household(second_property(bought=False, sold=True, selling_costs=costs))
    for account in doc['accounts']:
        account['balance'] = money(0 if account['kind'] == 'tfsa' else 600_000)
        if account['kind'] == 'non_reg':
            account['acb'] = 900_000
    results = run(doc, time_step=time_step)
    held, sold = results[SELL - 1].superficial_loss_pended, results[SELL]
    assert held > 0
    assert sold.sale_proceeds_invested == pytest.approx(bought, abs=0.01)
    if bought > 0:
        assert sold.superficial_loss_denied > held
        assert sold.superficial_loss_pended == sold.superficial_loss_released == 0
    else:
        assert sold.superficial_loss_denied == 0
        assert sold.superficial_loss_pended > 0
        assert sold.superficial_loss_released == held
