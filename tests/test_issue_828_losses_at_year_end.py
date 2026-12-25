"""Issue #828: at the end of the year, losses give back the tax they should have lowered.

A property's tax, a loan prepayment's and a sale made before the loss are all charged on the
whole gain. The end of the year compares the tax charged with the tax that the losses leave,
and gives the difference back. Every amount is invented."""
from unittest.mock import patch

import pytest

import output_plugins
from countries.canada.adapter import CanadaAdapter
from countries.canada.withdrawal_tax import BracketTax, Income
from liquidation_waterfall import summarize_solvency
from rule_registry import RULES
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import default_tax_provider
from trajectory_invariants import run_invariant
from year_result import YearResult

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
OAS, OAS_THRESHOLD = 8_908.0, 95_323.0
TAX = BracketTax(2026, default_tax_provider().get_combined_brackets(2026, 'quebec'), OAS_THRESHOLD)


def income_tax(income):
    return TAX({'primary': income})['primary'].income_tax


def adult(role, pay=0, pension=0, **accounts):
    """45 years old and working, or 67 and retired when there is a pension."""
    return {'role': role, 'id': role, 'gross_income': pay, 'birth_year': 1959 if pension else 1981,
            'retirement_age': 65, 'cpp_monthly_estimated': 0, 'pension_income_annual': pension,
            'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **accounts}


def rental(gain, owner='primary', year=2026):
    """A rental without a loan, sold for ``gain`` more than it cost."""
    return [{'id': 'rental', 'kind': 'rental', 'secured_share': 0.0, 'net_equity': gain + 100_000.0,
             'value_share': gain + 100_000.0, 'acb_share': 100_000.0,
             'sale': {'year': year, 'selling_costs': 0.0, 'owner_roles': {owner: 1.0},
                      'designated_principal_residence_years': []}}]


def kept_rental():
    """A rental that nobody sells. It brings the first adult 80,000 a year."""
    return {**rental(200_000.0)[0], 'id': 'kept', 'sale': None, 'rental': {
        'gross_rent_annual': 80_000, 'expenses_annual': 0, 'mortgage_interest_annual': 0,
        'owner_roles': {'primary': 1.0}, 'cca': None}}


def run(mode, *, members=None, investments=(0.0, 0.0), past=None, held=(), bills=(), spending=0.0,
        years=1, living_costs=1.0, borrowed=None, credit=None, **config):
    """A Quebec couple. ``investments`` is their value and their cost. ``bills`` are paid once,
    one a year. ``past`` is the taxable part of older losses, by adult. ``credit`` is a minimum
    tax paid before, which can come back."""
    built = SimulationConfig(**{**dict(
        projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, province='quebec', house_value=0, mortgage_balance=0, margin_available=0,
        savings_rate=0.0, children=[], time_step=mode, living_costs=living_costs,
        family_members=members or [adult('primary', 100_000), adult('spouse', 100_000)],
        portfolio_data={'accounts': {'non_reg': {'balance': investments[0], 'cost_basis': investments[1]}}},
        cash_flows=[{'year': 2026 + i, 'amount': -bill} for i, bill in enumerate(bills) if bill],
        retirement_data={'spending_target': spending, 'oas_annual_max': OAS,
                         'oas_clawback_threshold': OAS_THRESHOLD,
                         'drawdown_order': ['tfsa', 'non_reg', 'rrsp'],
                         'liquidate_to_target': borrowed is not None}), **config})
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built), use_readvanceable=borrowed is not None)
    canada = simulation._state.jurisdiction_state['canada']
    if borrowed is not None:
        canada['sm_investment_balance'], canada['sm_investment_cost_basis'] = borrowed
        canada['readvance_heloc_balance'] = 0.0
    canada['capital_loss_carryforward'] = dict(past or {})
    if credit is not None:
        canada['amt_credit_buckets'] = [credit]
    canada['superficial_loss_pending'] = [{'year': 2025, **entry} for entry in held]
    return simulation.run()


def depreciated_rental(undepreciated):
    """A rental that cost 300,000 and is sold for 150,000. What is left undepreciated above that price
    lowers the owner's other income (a terminal loss)."""
    return {**rental(-150_000.0)[0], 'id': 'depreciated', 'net_equity': 150_000.0, 'value_share': 150_000.0,
            'acb_share': 300_000.0, 'rental': {
                'gross_rent_annual': 0, 'expenses_annual': 0, 'mortgage_interest_annual': 0, 'owner_roles': {'primary': 1.0},
                'cca': {'class': 1, 'rate': 0.0, 'capital_cost': 300_000.0, 'opening_ucc': undepreciated}}}


# ---- how much of a loss is used ----

def test_a_loss_of_the_year_comes_first_and_the_rest_of_the_past_one_waits():
    from capital_loss_carryforward import losses_to_use
    assert losses_to_use(Income(pay=50_000, taxable_gains=30_000), 20_000, 40_000) == (20_000, 10_000)


def test_a_past_loss_waits_whole_when_no_income_is_left_to_tax():
    """An interest deduction already leaves nothing to tax. A loss of the year is used anyway."""
    from capital_loss_carryforward import losses_to_use
    income = Income(taxable_gains=30_000, interest_paid=30_000)
    assert losses_to_use(income, 0, 40_000) == (0, 0)
    assert losses_to_use(income, 10_000, 40_000) == (10_000, 0)


@pytest.mark.parametrize('gain_first', [True, False])
def test_the_order_of_the_sales_does_not_change_the_final_tax(gain_first):
    """A gain of 100,000 that a loss covers, and an RRSP withdrawal of 100,000. The first sale
    is taxed in the low brackets, and the second on top of it."""
    from capital_loss_carryforward import losses_to_use
    gain, rrsp = Income(taxable_gains=50_000), Income(rrsp=100_000)
    first, second = (gain, rrsp) if gain_first else (rrsp, gain)
    charged = income_tax(first) + (income_tax(first + second) - income_tax(first))
    now, _ = losses_to_use(first + second, 50_000, 0)
    refund = income_tax(first + second) - income_tax((first + second).plus('taxable_gains', -now))
    assert refund == pytest.approx(21_949.35, abs=0.01)
    assert charged - refund == pytest.approx(income_tax(rrsp), abs=0.01) == pytest.approx(30_224.95, abs=0.01)


# ---- property sales ----

@MODES
def test_a_past_loss_lowers_the_tax_on_a_sold_property(mode):
    without = run(mode, properties=rental(200_000.0))[0]
    year = run(mode, properties=rental(200_000.0), past={'primary': 40_000.0})[0]
    assert year.sale_disposition_tax == without.sale_disposition_tax
    saved = income_tax(Income(pay=200_000)) - income_tax(Income(pay=160_000))
    assert year.capital_loss_refund == pytest.approx(saved, abs=0.01)
    assert year.non_reg_balance == pytest.approx(without.non_reg_balance + saved, abs=0.01)
    assert year.non_reg_acb == pytest.approx(without.non_reg_acb + saved, abs=0.01)
    assert year.capital_loss_carryforward == 0


@MODES
def test_only_the_part_that_covers_a_gain_leaves_the_ledger(mode):
    year = run(mode, properties=rental(200_000.0), past={'primary': 130_000.0})[0]
    assert year.capital_loss_offset_priced == 100_000
    assert year.capital_loss_carryforward == 30_000


@MODES
def test_the_taxable_gain_of_a_home_follows_the_same_rule(mode):
    home = {'year': 2026, 'value_share': 300_000.0, 'acb_share': 100_000.0, 'selling_costs': 0.0,
            'owner_roles': {'primary': 1.0}, 'designated_principal_residence_years': []}
    year = run(mode, house_value=300_000.0, principal_sale=home, past={'primary': 40_000.0})[0]
    assert year.capital_loss_refund == pytest.approx(
        income_tax(Income(pay=200_000)) - income_tax(Income(pay=160_000)), abs=0.01)


@MODES
def test_a_loss_never_lowers_the_other_adults_tax(mode):
    year = run(mode, properties=rental(200_000.0, owner='spouse'), past={'primary': 40_000.0})[0]
    assert year.capital_loss_refund == 0
    assert year.capital_loss_carryforward == 40_000


@MODES
def test_a_loss_made_after_the_property_sale_counts(mode):
    """The price of the rental, 300,000, doesn't pay a bill of 600,000. The investments sold for
    the rest are worth half of their cost. The household says that it buys something else."""
    declared = {'superficial_loss_substitute_pairs': [['A', 'B']]}
    sold = dict(properties=rental(200_000.0), bills=[600_000.0], investments=(900_000.0, 1_800_000.0))
    held, counted = run(mode, **sold)[0], run(mode, **sold, **declared)[0]
    assert held.capital_loss_refund == 0
    assert counted.realized_capital_loss > 200_000
    assert counted.capital_loss_refund == pytest.approx(counted.sale_disposition_tax, abs=0.01)


LOAN_REPAID = dict(
    consumer_loans=[{'id': 'loan', 'kind': 'personal_loan', 'balance': 60_000.0, 'rate': 0.0,
                     'payment_monthly': 0.0, 'amortization_years': 10}],
    loan_prepayments=[{'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 50_000.0,
                       'on': '2026-06-01', 'source': 'non_reg', 'penalty': None}])


@MODES
def test_a_past_loss_gives_back_the_tax_of_a_loan_prepayment(mode):
    """50,000 of investments pay a loan. Their gain is taxed in full when they are sold."""
    sold = dict(investments=(400_000.0, 100_000.0), **LOAN_REPAID)
    without, year = run(mode, **sold)[0], run(mode, **sold, past={'primary': 300_000.0})[0]
    gain = year.capital_loss_offset_priced
    assert gain == pytest.approx(without.realized_capital_gains / 2) and gain > 18_750
    tax = income_tax(Income(pay=100_000, taxable_gains=gain)) - income_tax(Income(pay=100_000))
    assert year.capital_loss_refund == pytest.approx(tax, abs=0.01)
    assert year.capital_loss_carryforward == pytest.approx(300_000 - gain)


# ---- OAS ----

RETIREE = [adult('primary', pension=90_000), adult('spouse', pension=10_000)]


@MODES
def test_a_past_loss_gives_back_no_oas_and_a_loss_of_the_year_does(mode):
    """The rental's gain takes back all of the first adult's OAS. A loss of the year lowers net
    income, and an older one lowers taxable income only (CRA, line 12700)."""
    sold = dict(members=RETIREE, properties=rental(100_000.0), spending=100_000 + 2 * OAS - 5_000)
    past = run(mode, **sold, past={'primary': 50_000.0})[0]
    without = run(mode, **sold)[0]
    assert without.oas_income < 2 * OAS - 5_000
    assert past.oas_income == without.oas_income
    assert past.capital_loss_refund == pytest.approx(without.sale_disposition_tax, abs=0.01)
    of_the_year = run(mode, **sold, investments=(200_000.0, 800_000.0), bills=[100_000.0],
                      superficial_loss_substitute_pairs=[['A', 'B']])[0]
    assert of_the_year.realized_capital_loss > 100_000
    oas = 0.15 * 50_000
    assert of_the_year.capital_loss_refund == pytest.approx(without.sale_disposition_tax + oas, abs=0.01)
    assert (of_the_year.oas_income + of_the_year.forced_liquidation_oas_taken_back
            == pytest.approx(without.oas_income + oas, abs=0.01))


# ---- a RRIF minimum taxed on top of a gain ----

@MODES
def test_the_refund_counts_the_tax_that_a_gain_adds_to_the_rrif_minimum(mode):
    """A planned withdrawal has a gain, then the minimum is taxed on top of it. A loss held since
    last year is allowed at the end of this year and covers the gain, so both taxes fall."""
    pension, minimum = 40_000, 500_000 * 0.0582
    old = [{**adult('primary', pension=pension, rrsp_balance=500_000), 'birth_year': 1951}, adult('spouse')]
    held = [{'owner': 'primary', 'amount': 400_000.0, 'sold': 100_000.0, 'account': 'non_reg'}]
    year = run(mode, members=old, investments=(300_000.0, 0.0), spending=150_000, held=held)[0]
    gain = year.capital_loss_offset_priced
    assert gain == pytest.approx(year.realized_capital_gains / 2) and gain > 20_000
    assert year.forced_rrif_withdrawal == pytest.approx(minimum)
    after_a_pension = income_tax(Income(pay=pension + gain)) - income_tax(Income(pay=pension))
    last = income_tax(Income(pay=pension + minimum + gain)) - income_tax(Income(pay=pension + minimum))
    assert year.capital_loss_refund == pytest.approx(last, abs=0.01)
    assert last > after_a_pension + 1_000


@MODES
def test_the_refund_is_never_more_than_the_tax_charged(mode):
    """A retired landlord. The tax on the property counts the rent of 80,000, and the tax on the
    withdrawal leaves it out (#329). Without a limit, the refund would be 24,659.96."""
    year = run(mode, members=[adult('primary', pension=30_000), adult('spouse', pension=10_000)],
               properties=[kept_rental(), *rental(10_000.0)], investments=(400_000.0, 0.0), spending=140_000,
               held=[{'owner': 'primary', 'amount': 900_000.0, 'sold': 100_000.0, 'account': 'non_reg'}])[0]
    assert year.sale_disposition_tax > 0
    assert year.capital_loss_refund == pytest.approx(17_111.08, abs=0.01)


@MODES
@pytest.mark.parametrize('sold, refund', [([], 13_353.31), (rental(10_000.0, owner='spouse'), 13_353.31)])
def test_a_property_that_the_other_adult_sells_leaves_a_landlords_refund_alone(mode, sold, refund):
    """The first adult keeps a rental and sells investments. Their tax left the rent out, so their
    refund does too."""
    old = [{**adult('primary', pension=30_000, rrsp_balance=400_000), 'birth_year': 1951}, adult('spouse', pension=10_000)]
    year = run(mode, members=old, properties=[kept_rental(), *sold], investments=(400_000.0, 0.0),
               spending=140_000, held=[{'owner': 'primary', 'amount': 900_000.0, 'sold': 100_000.0, 'account': 'non_reg'}])[0]
    assert year.capital_loss_refund == pytest.approx(refund, abs=0.01)


@MODES
@pytest.mark.parametrize('interest', [0.0, 30_000.0])
@pytest.mark.parametrize('sells_home', [True, False])
def test_the_refund_counts_a_landlords_rent_and_interest_when_they_sell_a_property(mode, interest, sells_home):
    """The property's tax counted both. The refund takes 20,000 off the same income. The
    model doesn't tax OAS."""
    loan = dict(heloc_opening_balance=600_000.0, heloc_opening_investment_portion=1.0, heloc_rate=0.05) if interest else {}
    home = {'year': 2026, 'value_share': 2_000_000.0, 'acb_share': 1_900_000.0, 'selling_costs': 0.0,
            'owner_roles': {'primary': 1.0}, 'designated_principal_residence_years': []}
    sale = dict(properties=[kept_rental()], principal_sale=home) if sells_home else dict(
        properties=[kept_rental(), *rental(100_000.0)])
    year = run(mode, members=[adult('primary', pension=30_000), adult('spouse', pension=10_000)], house_value=2_000_000.0,
               non_reg_yield_rate=0.02, past={'primary': 20_000.0}, **sale, **loan)[0]
    income = 30_000 + 80_000 + 50_000 - interest
    assert year.capital_loss_refund == pytest.approx(
        income_tax(Income(pay=income)) - income_tax(Income(pay=income - 20_000)), abs=0.01)


@MODES
@pytest.mark.parametrize('depreciated_first', [True, False])
def test_a_terminal_loss_does_not_lower_the_refund(mode, depreciated_first):
    """One rental has a gain, and another a terminal loss of 50,000. A past loss covers the gain. The
    tax that the terminal loss saved stays saved."""
    properties = [*rental(20_000.0), depreciated_rental(200_000.0)]
    sold = dict(members=[adult('primary', pension=60_000), adult('spouse')],
                properties=properties[::-1] if depreciated_first else properties)
    without, year = run(mode, **sold)[0], run(mode, **sold, past={'primary': 10_000.0})[0]
    assert year.capital_loss_refund == pytest.approx(
        income_tax(Income(pay=20_000)) - income_tax(Income(pay=10_000)), abs=0.01)
    assert year.non_reg_balance - without.non_reg_balance == pytest.approx(year.capital_loss_refund, abs=0.01)


@MODES
@pytest.mark.parametrize('undepreciated', [210_000.0, 250_000.0])
def test_a_terminal_loss_returns_the_past_loss_that_a_withdrawal_used(mode, undepreciated):
    """The planned withdrawal's price used a part of the past loss. The rental's terminal loss then
    leaves no income to tax, so the past loss waits whole."""
    year = run(mode, members=[adult('primary', pension=20_000), adult('spouse', pension=10_000)],
               properties=[depreciated_rental(undepreciated)], investments=(300_000.0, 0.0), spending=120_000,
               past={'primary': 60_000.0})[0]
    assert year.realized_capital_gains > 60_000
    assert (year.capital_loss_offset_priced, year.capital_loss_carryforward) == (0, 60_000)
    assert year.capital_loss_refund == 0


@MODES
def test_a_landlords_terminal_loss_does_not_free_a_past_loss_already_used(mode):
    """The withdrawal used a part of the past loss. The tax that the terminal loss saved counted the
    rent, so there was still income for that part to lower. Only the rest is left for the next year."""
    first, second = run(
        mode, years=2, members=[adult('primary', pension=20_000), adult('spouse', pension=10_000)],
        properties=[kept_rental(), depreciated_rental(210_000.0), *rental(100_000.0, year=2027)],
        investments=(300_000.0, 0.0), spending=117_816, past={'primary': 60_000.0})
    used = first.realized_capital_gains / 2
    assert used == pytest.approx(35_000, abs=1)
    assert first.capital_loss_offset_priced == pytest.approx(used)
    assert first.capital_loss_carryforward == pytest.approx(60_000 - used)
    assert first.capital_loss_refund == 0
    assert second.capital_loss_offset_priced == pytest.approx(60_000 - used)
    assert second.capital_loss_carryforward == pytest.approx(0, abs=0.01)


@MODES
@pytest.mark.parametrize('recapture', [60_000.0, 110_000.0])
def test_a_landlords_past_loss_is_used_once_when_a_recapture_hides_the_terminal_loss(mode, recapture):
    """The recapture of a second rental is as large as the terminal loss, or larger. The withdrawal has
    a taxable gain of 35,000, and next year's sale one of 50,000."""
    recaptured = {**depreciated_rental(150_000.0 - recapture), 'id': 'recaptured'}
    first, second = run(
        mode, years=2, members=[adult('primary', pension=20_000), adult('spouse', pension=10_000)],
        properties=[kept_rental(), depreciated_rental(210_000.0), recaptured, *rental(100_000.0, year=2027)],
        investments=(300_000.0, 0.0), spending=117_816, past={'primary': 60_000.0})
    used = first.capital_loss_offset_priced + second.capital_loss_offset_priced
    assert (first.realized_capital_gains, used) == (70_000, pytest.approx(60_000))
    assert first.capital_loss_offset_priced == pytest.approx(35_000)
    assert second.capital_loss_carryforward == pytest.approx(0, abs=0.01)


@MODES
def test_the_refund_gives_back_no_more_oas_than_was_taken(mode):
    """A landlord sells a small rental, and the borrowed portfolio at a gain that a loss covers. The
    portfolio's price left the rent out and took no OAS back. With the rent, 5,370.25 would be due (#329)."""
    year = run(mode, members=[adult('primary', pension=30_000), adult('spouse', pension=10_000)],
               properties=[kept_rental(), *rental(10_000.0)], investments=(50_000.0, 300_000.0),
               borrowed=(400_000.0, 0.0), house_value=900_000.0, spending=150_000,
               superficial_loss_substitute_pairs=[['A', 'B']], **LOAN_REPAID)[0]
    assert year.capital_loss_refund > 10_000
    assert year.oas_income == pytest.approx(2 * OAS)


# ---- the minimum tax ----

def with_minimum_tax(mode, **config):
    """The year, and the income that its minimum tax starts from."""
    bases, real = [], RULES['amt']

    def minimum_tax(ws, ctx):
        fired = real(ws, ctx)
        bases.append(ws.amt_taxable_income)
        return fired

    with patch.dict(RULES, amt=minimum_tax):
        return run(mode, **config)[0], bases[0]


@MODES
@pytest.mark.parametrize('past, settled', [(10_000.0, 10_000.0), (300_000.0, None)])
def test_the_minimum_tax_starts_from_the_final_income(mode, past, settled):
    """The losses also cover a sold property's gain, which this tax doesn't read yet (#610). So
    they lower its income by the gain of the investments at most."""
    sold = dict(investments=(400_000.0, 100_000.0), properties=rental(100_000.0), **LOAN_REPAID)
    (without, before), (year, after) = with_minimum_tax(mode, **sold), with_minimum_tax(mode, **sold, past={'primary': past})
    investments = (without.realized_capital_gains - 100_000) / 2
    assert 18_750 < investments < 40_000
    assert year.capital_loss_offset_priced == pytest.approx(settled or investments + 50_000)
    assert before - after == pytest.approx(settled or investments)


@MODES
def test_what_the_planned_withdrawal_used_is_not_taken_off_the_minimum_tax_again(mode):
    """The withdrawal's price used 60,000 of the past loss or less, and the rental uses the rest."""
    sold = dict(members=RETIREE, properties=rental(100_000.0), investments=(300_000.0, 0.0), spending=150_000 + 2 * OAS)
    priced = with_minimum_tax(mode, **{**sold, 'properties': []}, past={'primary': 60_000.0})
    both = with_minimum_tax(mode, **sold, past={'primary': 60_000.0})
    assert priced[0].capital_loss_refund == 0 < both[0].capital_loss_refund
    assert both[1] - priced[1] == pytest.approx(both[0].oas_income - priced[0].oas_income, abs=0.01)


@MODES
def test_one_adults_loss_does_not_lower_the_minimum_tax_on_the_others_gain(mode):
    """The first adult sells investments to repay a loan. The second adult's past loss covers the
    gain of their own rental, which this tax doesn't read yet (#610)."""
    sold = dict(investments=(400_000.0, 100_000.0), properties=rental(100_000.0, owner='spouse'), **LOAN_REPAID)
    without, year = with_minimum_tax(mode, **sold), with_minimum_tax(mode, **sold, past={'spouse': 50_000.0})
    assert year[0].capital_loss_refund > 10_000
    assert year[1] == without[1]


@MODES
@pytest.mark.parametrize('shared_first', [True, False])
def test_the_gains_of_two_rentals_stay_out_of_the_minimum_tax(mode, shared_first):
    """The first adult owns one rental, and half of another. Their loss covers their part of both
    gains, and the gain of the investments."""
    shared = {**rental(40_000.0)[0], 'id': 'shared'}
    shared['sale'] = {**shared['sale'], 'owner_roles': {'primary': 0.5, 'spouse': 0.5}}
    properties = [*rental(100_000.0), shared]
    sold = dict(investments=(400_000.0, 100_000.0), properties=properties[::-1] if shared_first else properties, **LOAN_REPAID)
    (without, before), (year, after) = with_minimum_tax(mode, **sold), with_minimum_tax(mode, **sold, past={'primary': 300_000.0})
    investments = (without.realized_capital_gains - 140_000) / 2
    assert investments > 18_750
    assert year.capital_loss_offset_priced == pytest.approx(investments + 50_000 + 10_000)
    assert before - after == pytest.approx(investments)


@MODES
def test_a_loss_of_the_year_lowers_the_minimum_tax_once(mode):
    """All the investments are sold at a loss of 60,000 to repay a loan, and a part of the borrowed
    portfolio at a larger gain. The loss is taken off the gain once."""
    year, base = with_minimum_tax(
        mode, members=RETIREE, investments=(50_000.0, 110_000.0), borrowed=(400_000.0, 0.0), house_value=900_000.0,
        spending=170_000, superficial_loss_substitute_pairs=[['A', 'B']], **LOAN_REPAID)
    gain_less_loss = year.realized_capital_gains
    assert year.realized_capital_loss == pytest.approx(60_000) and 1_000 < gain_less_loss < 60_000
    assert base == pytest.approx(90_000 + 10_000 + year.oas_income + gain_less_loss / 2, abs=0.01)


# ---- the emergency sale ----

@MODES
def test_the_emergency_sale_uses_past_losses_so_the_rrsp_stays(mode):
    """No income, and 100,000 to pay. The investments are worth 100,000 and cost nothing. The
    past losses cover the whole gain."""
    nobody = [adult('primary', rrsp_balance=100_000), adult('spouse')]
    year = run(mode, members=nobody, investments=(100_000.0, 0.0), living_costs=100_000.0,
               past={'primary': 50_000.0})[0]
    assert year.total_rrsp == 100_000
    assert (year.ruined, year.forced_liquidation_tax, year.capital_loss_refund) == (False, 0, 0)
    assert year.capital_loss_carryforward == pytest.approx(0, abs=0.01)


@MODES
def test_the_emergency_sale_uses_past_losses_so_the_bills_are_paid(mode):
    year = run(mode, members=[adult('primary'), adult('spouse')], investments=(100_000.0, 0.0),
               living_costs=100_000.0, past={'primary': 50_000.0})[0]
    assert year.solvency_shortfall - year.solvency_covered == pytest.approx(0, abs=0.01)
    assert not year.ruined


@MODES
def test_the_emergency_sale_uses_what_the_planned_withdrawal_left(mode):
    """The withdrawal's price uses a part of the past loss of 30,000. The emergency sale's price uses
    the rest, so nothing is left to give back."""
    year, minimum_tax_base = with_minimum_tax(
        mode, members=[adult('primary', pension=60_000), adult('spouse')], investments=(400_000.0, 0.0),
        spending=80_000 + OAS, bills=[60_000.0], past={'primary': 30_000.0})
    sold = 400_000 - year.non_reg_balance
    income = 60_000 + sold / 2 - 30_000
    charged = income_tax(Income(pay=income)) - income_tax(Income(pay=60_000))
    assert year.forced_liquidation_tax == pytest.approx(charged, abs=0.01) and charged > 4_000
    assert (year.capital_loss_offset_priced, year.capital_loss_refund) == (pytest.approx(30_000), pytest.approx(0, abs=0.01))
    assert minimum_tax_base == pytest.approx(income + year.oas_income, abs=0.01)


@MODES
def test_a_loss_held_since_last_year_gives_back_the_tax_of_an_emergency_sale(mode):
    """The loss is allowed after the sale, which paid its whole tax."""
    year = run(mode, investments=(400_000.0, 0.0), bills=[200_000.0],
               held=[{'owner': 'primary', 'amount': 400_000.0, 'sold': 1.0, 'account': 'non_reg'}])[0]
    assert year.capital_loss_refund == pytest.approx(year.forced_liquidation_tax) and year.forced_liquidation_tax > 10_000


@MODES
def test_a_past_loss_gives_back_the_tax_of_a_sale_that_pays_interest(mode):
    year = run(mode, investments=(400_000.0, 0.0), past={'primary': 200_000.0}, house_value=1_000_000.0,
               heloc_opening_balance=600_000.0, heloc_opening_investment_portion=0.0, heloc_rate=0.05,
               capitalize_interest=False)[0]
    assert year.capital_loss_refund == pytest.approx(year.heloc_servicing_tax) and year.heloc_servicing_tax > 5_000


@MODES
def test_no_dollar_of_loss_is_used_twice(mode):
    """A planned withdrawal uses part of the past loss, and the rental uses the rest."""
    year = run(mode, members=RETIREE, properties=rental(100_000.0), investments=(300_000.0, 0.0),
               spending=150_000 + 2 * OAS, past={'primary': 60_000.0})[0]
    used = year.capital_losses_by_owner['primary']['used']
    assert used == pytest.approx(60_000)
    assert year.capital_loss_refund > 0
    assert year.capital_loss_carryforward == pytest.approx(0, abs=0.01)


# ---- where the refund goes ----

@MODES
def test_the_refund_pays_the_unpaid_bills_first(mode):
    """Everything is sold, and the bills still aren't paid. The refund goes to them."""
    sold = dict(properties=rental(200_000.0), bills=[1_000_000.0])
    without, year = run(mode, **sold)[0], run(mode, **sold, past={'primary': 40_000.0})[0]
    assert year.solvency_covered - without.solvency_covered == pytest.approx(year.capital_loss_refund + (
        without.forced_liquidation_tax - year.forced_liquidation_tax), abs=0.01)
    assert year.non_reg_balance == 0
    assert year.ruined


@MODES
def test_a_refund_that_pays_every_bill_ends_the_ruin(mode):
    sold = dict(properties=rental(200_000.0), bills=[430_000.0])
    without, year = run(mode, **sold)[0], run(mode, **sold, past={'primary': 100_000.0})[0]
    unpaid = without.solvency_shortfall - without.solvency_covered
    assert without.ruined and 0 < unpaid < year.capital_loss_refund
    assert not year.ruined
    assert year.non_reg_balance == pytest.approx(year.capital_loss_refund - unpaid, abs=0.01)


@MODES
def test_the_refund_lowers_the_retirement_spending_that_is_not_paid(mode):
    year = run(mode, members=RETIREE, investments=(100_000.0, 0.0), spending=250_000,
               held=[{'owner': 'primary', 'amount': 900_000.0, 'sold': 1.0, 'account': 'non_reg'}])[0]
    assert year.capital_loss_refund > 10_000 and year.ruined
    assert year.spending_unpaid == pytest.approx(year.solvency_shortfall - year.solvency_covered, abs=0.01)


@MODES
def test_a_refund_that_pays_bills_buys_nothing_and_denies_nothing(mode):
    year = run(mode, properties=rental(200_000.0), investments=(300_000.0, 1_000_000.0), bills=[2_000_000.0],
               past={'primary': 40_000.0})[0]
    assert year.capital_loss_refund > 10_000 and year.non_reg_balance == 0
    assert year.superficial_loss_denied == 0
    assert year.capital_losses_by_owner['primary']['held'] == pytest.approx(700_000)


@MODES
@pytest.mark.parametrize('of_the_year', [True, False])
def test_the_records_of_the_year_hold_the_final_figures(mode, of_the_year):
    """The rules that come after read the income, the tax and the OAS that the losses leave."""
    losses = dict(investments=(200_000.0, 800_000.0), bills=[100_000.0],
                  superficial_loss_substitute_pairs=[['A', 'B']]) if of_the_year else dict(past={'primary': 50_000.0})
    seen, real = [], RULES['amt']
    with patch.dict(RULES, amt=lambda ws, ctx: seen.append(ws) or real(ws, ctx)):
        year = run(mode, members=RETIREE, properties=rental(100_000.0), spending=100_000 + 2 * OAS - 5_000, **losses)[0]
    ws, income = seen[0], seen[0].sale_income_by_owner['primary']
    assert year.capital_loss_refund > 10_000
    assert (income.taxable_gains, income.losses_carried_forward) == pytest.approx((0, 0) if of_the_year else (50_000, 50_000))
    assert ws.withdrawal_tax_by_owner['primary'] == pytest.approx(0, abs=0.01)
    # Without the gain, a pension of 90,000 and the OAS are above the threshold by 3,585, and only
    # the loss of the year leaves that much.
    assert ws.oas_taken_back_by_owner['primary'] == pytest.approx(
        0.15 * (90_000 + OAS - OAS_THRESHOLD) if of_the_year else 0.15 * 50_000, abs=0.01)


@MODES
def test_the_refund_of_the_last_year_is_in_the_final_worth(mode):
    """Nobody is owed anything, so the refund is invested, at what it cost."""
    without = run(mode, properties=rental(200_000.0))[-1]
    last = run(mode, properties=rental(200_000.0), past={'primary': 40_000.0})[-1]
    assert last.capital_loss_refund > 10_000
    assert last.total_assets == pytest.approx(without.total_assets + last.capital_loss_refund, abs=0.01)
    assert last.non_reg_acb == pytest.approx(without.non_reg_acb + last.capital_loss_refund, abs=0.01)


@MODES
def test_an_invested_refund_denies_a_loss_that_is_still_held(mode):
    """A bill sells investments below cost, and that loss is held. The refund for the rental buys
    investments again. The part of the loss that it buys back is denied, and the refund stays."""
    sold = dict(properties=rental(10_000.0), investments=(500_000.0, 1_000_000.0), bills=[300_000.0])
    without, year = run(mode, **sold)[0], run(mode, **sold, past={'primary': 5_000.0})[0]
    refund = year.capital_loss_refund
    assert refund == pytest.approx(income_tax(Income(pay=100_000, taxable_gains=5_000))
                                   - income_tax(Income(pay=100_000)), abs=0.01)
    # The rental's price joins the investments at what it cost, so the loss of 500,000 is spread
    # over both.
    value = without.non_reg_balance + without.solvency_covered
    denied = year.superficial_loss_denied - without.superficial_loss_denied
    assert denied == pytest.approx(refund * 500_000 / value, abs=0.01) and denied > 1_000
    assert year.non_reg_acb == pytest.approx(without.non_reg_acb + refund + denied, abs=0.01)


@MODES
def test_the_yearly_checks_hold_with_a_refund(mode):
    rows = run(mode, properties=rental(900_000.0, year=2027), investments=(1_000_000.0, 2_000_000.0),
               living_costs=400_000.0, years=3)
    assert rows[1].capital_loss_refund > 0
    for check in ('capital_loss_pool_conserved', 'capital_losses_accounted'):
        assert run_invariant(check, rows) == []


# ---- the report ----

def solvency_report(capsys, years):
    output_plugins._print_solvency_report([{'label': 'As declared', 'solvency': summarize_solvency(years)}])
    return capsys.readouterr().out


def test_the_report_says_what_losses_gave_back(capsys):
    """The table's tax is the one charged at the sale, so the refund is said below it."""
    refunds = {1: 1_500.0, 2: 0.0, 3: 2_000.4}
    printed = solvency_report(capsys, [
        YearResult(year=year, living_costs_known=True, forced_liquidation_tax=4_000.0, capital_loss_refund=refund)
        for year, refund in refunds.items()])
    assert '$          12,000' in printed
    assert ("As declared: capital losses gave back $3,500 of income tax and OAS at the end of the year "
            "(year 1: $1,500, year 3: $2,000).\n"
            '    The "Forced-sale tax" column shows what was charged at the sale, before that.\n') in printed


def test_the_report_says_nothing_without_a_refund(capsys):
    printed = solvency_report(capsys, [YearResult(year=1, living_costs_known=True)])
    assert 'Forced-sale tax' in printed and 'gave back' not in printed and 'before that' not in printed
