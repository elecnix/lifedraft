"""Issue #715: rent, credits and pay reduce what a retired household withdraws.

The withdrawal was sized to the spending target less the pensions, whatever else came in.
A retired landlord sold as many investments as a neighbour without rent. The amount
received is now the one that the yearly cash check counts. No return, no inflation, and
every amount is invented.
"""

import pytest

from objective import MAX_AFTER_TAX_INCOME
from rule_registry import RULES, YearWorkingState
from test_issue_1083_interest_routing import SPENDING_TARGET, _retiree_with_rental_cfg, _run
from test_issue_691_emergency_sale_tax import MODES, OAS, first_year, retired, sale, tax, working

TARGET = 40_000
LEFT_TO_FIND = TARGET - OAS  # 31,092
RENT_AFTER_TAX = 17_165.28  # 20,000 of rent, taxed alone
LOW_RATE = 0.2569  # Quebec and federal, first bracket of 2026


def flat(rent, expenses=0):
    """As the household document is mapped: no key for a sale or a depreciation that isn't declared."""
    return {'id': 'flat', 'kind': 'rental', 'net_equity': 200_000, 'rental': {
        'gross_rent_annual': rent, 'expenses_annual': expenses, 'mortgage_interest_annual': 0,
        'owner_roles': {'primary': 1.0}}}


def household(mode, *, savings=300_000, rrsp=0, born=1959, person=None, spending=TARGET, **config):
    adult = {**retired('primary', 0, rrsp_balance=rrsp), 'birth_year': born, 'cpp_monthly_estimated': 0, **(person or {})}
    return first_year(mode, [adult], spending=spending, pot=(savings, savings), **config)


def credits(**declared):
    return {'credits_by_year': {2026: declared}}


@MODES
@pytest.mark.parametrize('received, withdrawn', [
    ({}, 31_092.00),
    ({'properties': [flat(20_000)]}, 13_926.72),
    ({'person': credits(solidarity=500)}, 30_592.00),
], ids=['nothing', 'rent', 'credit'])
def test_what_is_received_reduces_the_withdrawal(mode, received, withdrawn):
    year = household(mode, **received)
    assert year.drawdown_net_delivered == pytest.approx(withdrawn, abs=0.01)
    assert year.non_reg_balance == pytest.approx(300_000 - withdrawn, abs=0.01)
    assert year.solvency_shortfall == 0
    assert MAX_AFTER_TAX_INCOME.evaluate([year]) == pytest.approx(TARGET, abs=0.01)


@MODES
@pytest.mark.parametrize('received, withdrawn', [
    ({}, 31_092.00),
    ({'properties': [flat(20_000)]}, 13_926.72),
    ({'person': credits(solidarity=500)}, 30_592.00),
], ids=['nothing', 'rent', 'credit'])
def test_an_rrsp_pays_no_tax_on_money_that_is_not_needed(mode, received, withdrawn):
    """The tax is still the one of a withdrawal without rent under it (#329)."""
    year = household(mode, savings=0, rrsp=600_000, **received)
    assert 600_000 - year.total_rrsp == pytest.approx(withdrawn / (1 - LOW_RATE), abs=0.1)


@MODES
def test_rent_above_the_target_leaves_nothing_to_withdraw(mode):
    year = household(mode, properties=[flat(80_000)])
    assert year.drawdown_net_delivered == 0
    assert year.non_reg_balance == pytest.approx(300_000)
    assert MAX_AFTER_TAX_INCOME.evaluate([year]) == pytest.approx(year.after_tax_income + OAS, abs=0.01)


@MODES
def test_a_flat_that_costs_money_is_paid_by_the_withdrawal(mode):
    """The planned withdrawal finds the 5,000, and the yearly check has nothing to sell for."""
    year = household(mode, properties=[flat(0, expenses=5_000)])
    assert year.drawdown_net_delivered == pytest.approx(LEFT_TO_FIND + 5_000, abs=0.01)
    assert year.solvency_shortfall == 0


@MODES
def test_the_pay_of_a_spouse_counts_after_the_same_tax_as_in_the_yearly_check(mode):
    couple = [{**retired('primary', 0), 'cpp_monthly_estimated': 0}, working('spouse', 60_000)]
    year = first_year(mode, couple, spending=80_000, pot=(300_000, 300_000))
    assert year.after_tax_income > 40_000
    assert year.after_tax_income + OAS + year.drawdown_net_delivered == pytest.approx(80_000, abs=0.01)


@MODES
def test_rent_leaves_more_of_the_minimum_to_reinvest(mode):
    without, rent = (household(mode, savings=0, rrsp=1_000_000, born=1950, properties=homes)
                     for homes in ([], [flat(20_000)]))
    assert without.forced_withdrawal_to_spending - rent.forced_withdrawal_to_spending == pytest.approx(
        RENT_AFTER_TAX, abs=0.01)
    assert rent.forced_withdrawal_reinvested - without.forced_withdrawal_reinvested == pytest.approx(
        RENT_AFTER_TAX, abs=0.01)


def test_the_tax_that_loan_interest_saves_on_rent_counts_too():
    """The interest is larger than the pension, so the rest of it lowers the tax on the rent."""
    for year in _run(_retiree_with_rental_cfg()):
        assert year.sm_interest_nondrawdown_tax_saving > 5_000
        assert (year.after_tax_income + year.cpp_income + year.oas_income + year.drawdown_net_delivered
                + year.forced_withdrawal_to_spending) == pytest.approx(SPENDING_TARGET, abs=0.01)


def test_a_loss_from_an_earlier_year_lowers_what_is_withdrawn():
    """The rental is bought in the second year. The interest of the first year had no income
    to come off, so the federal return uses it against the first rent."""
    config = _retiree_with_rental_cfg()
    config['properties'][0].update(net_equity=0, purchase={'year': 2027, 'closing_costs': 0.0})
    year = _run(config)[1]
    assert year.federal_non_capital_loss_nondrawdown_tax_saving > 1_000
    assert (year.after_tax_income + year.cpp_income + year.oas_income + year.drawdown_net_delivered
            + year.forced_withdrawal_to_spending) == pytest.approx(SPENDING_TARGET, abs=0.01)


def test_a_saving_larger_than_the_need_leaves_more_of_the_minimum_to_reinvest():
    """The rent, the QPP and the tax saved don't reach 48,000 once the minimum has taken back
    the OAS, so the minimum pays the rest and no more."""
    config = _retiree_with_rental_cfg(birth_year=1950)
    config['family']['members'][0]['rrsp_balance'] = 3_000_000
    config['retirement']['spending_target'] = 48_000
    year = _run(config)[0]
    assert year.sm_interest_nondrawdown_tax_saving > 5_000
    assert year.oas_income == year.drawdown_net_delivered == 0
    assert year.after_tax_income + year.cpp_income + year.forced_withdrawal_to_spending == pytest.approx(48_000, abs=0.01)


def test_the_tax_that_loan_interest_saves_is_counted_once():
    """By hand, for the first year: 50,000 of rent, 22,000 of interest and 2,400 of QPP.
    The QPP takes 2,400 of the interest, and the other 19,600 comes off the rent. The tax on the rent is
    lowered by the federal basic amount, 14% of 16,452."""
    year = _run(_retiree_with_rental_cfg())[0]
    saved = tax(50_000 - 19_600, 19_600)
    assert year.sm_interest_nondrawdown_tax_saving == pytest.approx(saved, abs=0.01)
    rent = 50_000 - tax(0, 50_000) + 0.14 * 16_452
    assert year.drawdown_net_delivered == pytest.approx(90_000 - 2_400 - OAS - rent - saved, abs=0.01)


@MODES
@pytest.mark.parametrize('owner', ['primary', 'spouse'])
@pytest.mark.parametrize('declared, less', [
    ({'tuition_by_year': {2026: 20_000}}, 20_000 * (0.14 + 0.08)),
    (credits(solidarity=500), 500),
], ids=['tuition', 'solidarity'])
def test_the_credits_of_either_adult_reduce_the_withdrawal(mode, owner, declared, less):
    """The adult with the credit owns the flat, so there is tax for the tuition to lower."""
    def withdrawn(extra):
        adults = [{**retired(role, 0), 'cpp_monthly_estimated': 0, **(extra if role == owner else {})}
                  for role in ('primary', 'spouse')]
        home = flat(60_000)
        home['rental']['owner_roles'] = {owner: 1.0}
        return first_year(mode, adults, spending=80_000, pot=(300_000, 300_000), properties=[home]).drawdown_net_delivered
    assert withdrawn({}) - withdrawn(declared) == pytest.approx(less, abs=0.01)


# --- the credits come before the withdrawal, so nothing in them may depend on it ---

STUDY_AND_CARE = {'tuition_by_year': {2026: 8_000},
                  **credits(medical_expenses=12_000, donations=5_000, solidarity=500)}


@MODES
def test_the_credits_read_nothing_that_the_year_changes(monkeypatch, mode):
    """Every field that the two rules read is an opening figure or tuition's own result."""
    read = set()

    class Watched(YearWorkingState):
        def __getattribute__(self, name):
            if not name.startswith('__'):
                read.add(name)
            return super().__getattribute__(name)

    for name in ('tuition_credit', 'credits'):
        def watch(ws, ctx, rule=RULES[name]):
            ws.__class__ = Watched
            try:
                return rule(ws, ctx)
            finally:
                ws.__class__ = YearWorkingState
        monkeypatch.setitem(RULES, name, watch)
    household(mode, person=STUDY_AND_CARE, properties=[flat(60_000)])
    assert read
    assert {field for field in read if not field.startswith('opening_')} == {
        'tuition_credit_applied_primary', 'tuition_credit_applied_spouse'}


@MODES
def test_the_credits_are_the_same_with_a_withdrawal_a_sale_and_an_oas_repayment(mode):
    landlord = dict(person={**STUDY_AND_CARE, 'pension_income_annual': 74_000}, properties=[flat(60_000)],
                    savings=0, rrsp=600_000)
    quiet = household(mode, spending=0, **landlord)
    busy = household(mode, spending=190_000, expense=60_000, **landlord)
    assert busy.drawdown_taxable > 10_000
    assert sale(busy)['gross_drawn'] > 10_000
    assert busy.oas_income < quiet.oas_income
    assert busy.after_tax_income == pytest.approx(quiet.after_tax_income)
