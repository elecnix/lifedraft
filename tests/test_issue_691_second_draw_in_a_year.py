"""Issue #691: two withdrawals in one year cost the same as one withdrawal of the total.

The emergency sale will use the planned withdrawal's own function, after a
planned withdrawal of the same year. These tests cover what that function needs
for it: what is left of the OAS to take back, a sale at a loss, and the tax of
each account. The second adult is the one of the issue's table: 81,000 of pension
and QPP, and 8,908 of OAS, in Quebec in 2026.
"""

import pytest

from countries.canada.retirement_transition import plan_drawdown_net
from tax_calculator import tax_on_income
from tax_data import default_tax_provider

BRACKETS = default_tax_provider().get_combined_brackets(2026, 'quebec')
OAS = 8_908.0


def withdraw(net, *, income=81_000.0, order=('rrsp',), pot=(0.0, 0.0), rrsp=1_000_000.0, **second_adult):
    return plan_drawdown_net(
        net, list(order), {'spouse_rrsp_balance': rrsp},
        non_reg_balance=pot[0], non_reg_acb=pot[1], marginal_rate=0.0, brackets=BRACKETS,
        oas_clawback_threshold=95_323.0,
        per_member={'primary': {'other_taxable_income': 16_000.0},
                    'spouse': {'other_taxable_income': income, 'oas_gross': OAS, **second_adult}})


def two_withdrawals(first_net, second_net, income=81_000.0):
    first = withdraw(first_net, income=income)
    second = withdraw(second_net, income=income + first.taxable_withdrawn,
                      oas_taken_back=first.oas_clawback)
    return first, second


def test_two_withdrawals_sell_as_much_as_one():
    first, second = two_withdrawals(20_000, 10_000)
    assert first.total_withdrawn + second.total_withdrawn == pytest.approx(66_564.04, abs=0.01)
    assert first.oas_clawback + second.oas_clawback == pytest.approx(OAS, abs=0.01)


@pytest.mark.parametrize('income', [16_000.0, 81_000.0, 100_000.0, 200_000.0])
@pytest.mark.parametrize('first_net, second_net', [(0, 30_000), (2_000, 3_000), (20_000, 10_000), (45_000, 30_000)])
def test_two_withdrawals_cost_the_same_as_one_at_any_income(income, first_net, second_net):
    """OAS not taken back, partly taken back and wholly taken back, before or during the withdrawals."""
    one = withdraw(first_net + second_net, income=income)
    first, second = two_withdrawals(first_net, second_net, income)
    assert first.total_withdrawn + second.total_withdrawn == pytest.approx(one.total_withdrawn, abs=0.01)
    assert first.oas_clawback + second.oas_clawback == pytest.approx(one.oas_clawback, abs=0.01)


def test_regression_the_first_withdrawal_books_all_the_oas_that_the_year_takes_back():
    """A pension of 100,000 is over the threshold by itself: 15% of everything above it is due."""
    plan = withdraw(5_000, income=100_000.0)
    due = 0.15 * (100_000 + OAS + plan.taxable_withdrawn - 95_323)
    assert plan.oas_clawback == pytest.approx(due, abs=0.01)


def test_one_adults_excess_never_lowers_what_the_other_owes():
    """The first adult has given back more than they owe. The second still owes 15% above the threshold."""
    plan = plan_drawdown_net(
        20_000, ['rrsp'], {'spouse_rrsp_balance': 1_000_000.0}, 0.0, 0.0, 0.0, brackets=BRACKETS,
        oas_clawback_threshold=95_323.0,
        per_member={'primary': {'other_taxable_income': 16_000.0, 'oas_gross': OAS, 'oas_taken_back': 3_000.0},
                    'spouse': {'other_taxable_income': 81_000.0, 'oas_gross': OAS}})
    assert plan.oas_clawback == pytest.approx(0.15 * (81_000 + OAS + plan.taxable_withdrawn - 95_323), abs=0.01)


def test_two_adults_who_both_give_oas_back_can_withdraw_twice():
    """The first withdrawal empties the first adult's RRSP. Each adult's own OAS goes to the second one."""
    incomes = {'primary': 90_000.0, 'spouse': 81_000.0}

    def couple(net, balances, drawn, taken_back):
        return plan_drawdown_net(
            net, ['rrsp'], balances, 0.0, 0.0, 0.0, brackets=BRACKETS, oas_clawback_threshold=95_323.0,
            per_member={who: {'other_taxable_income': income + drawn.get(who, 0.0), 'oas_gross': OAS,
                              'oas_taken_back': taken_back.get(who, 0.0)} for who, income in incomes.items()})
    start = {'rrsp_balance': 30_000.0, 'spouse_rrsp_balance': 1_000_000.0}
    one = couple(60_000, start, {}, {})
    first = couple(30_000, start, {}, {})
    left = {key: start[key] + first.balance_deltas[key] for key in start}
    second = couple(30_000, left, first.taxable_by_owner, first.oas_clawback_by_owner)
    assert first.oas_clawback_by_owner == pytest.approx({'primary': 5_037.75, 'spouse': 4_103.13}, abs=0.01)
    assert first.total_withdrawn + second.total_withdrawn == pytest.approx(one.total_withdrawn, abs=0.01)
    assert one.total_withdrawn == pytest.approx(128_112.17, abs=0.01)
    assert first.oas_clawback + second.oas_clawback == pytest.approx(13_945.75, abs=0.01)


def test_one_adult_alone_can_withdraw_twice_too():
    def alone(net, income, **booked):
        return plan_drawdown_net(net, ['rrsp'], {'rrsp_balance': 1_000_000.0}, 0.0, 0.0, 0.0,
                                 other_taxable_income=income, brackets=BRACKETS, oas_gross=OAS,
                                 oas_clawback_threshold=95_323.0, **booked)
    first = alone(20_000, 81_000.0)
    second = alone(10_000, 81_000.0 + first.taxable_withdrawn, oas_taken_back=first.oas_clawback)
    assert first.total_withdrawn + second.total_withdrawn == pytest.approx(66_564.04, abs=0.01)


def test_a_sale_at_a_loss_reports_the_loss_and_pays_no_tax():
    """Investments of 80,000 that cost 100,000: each dollar sold loses 25 cents."""
    plan = withdraw(40_000, order=('non_reg',), pot=(80_000, 100_000))
    assert plan.total_withdrawn == 40_000
    assert plan.realized_capital_loss == pytest.approx(-10_000, abs=0.01)
    assert (plan.realized_capital_gain, plan.taxable_withdrawn, plan.oas_clawback) == (0, 0, 0)
    assert plan.tax_by_balance == {'non_reg_balance': 0}


def test_a_sale_at_a_gain_reports_no_loss():
    plan = withdraw(40_000, order=('non_reg',), pot=(100_000, 80_000))
    assert plan.realized_capital_loss == 0
    assert plan.realized_capital_gain == pytest.approx(plan.total_withdrawn * 0.2, abs=0.01)


def test_each_account_reports_its_own_tax():
    """The investments' gain is the first adult's income, and the RRSP is the second adult's."""
    plan = withdraw(100_000, order=('non_reg', 'rrsp'), pot=(60_000, 20_000))
    sold = {key: -delta for key, delta in plan.balance_deltas.items()}
    assert sold['non_reg_balance'] == 60_000
    gain_tax = tax_on_income(16_000 + 20_000, BRACKETS) - tax_on_income(16_000, BRACKETS)
    rrsp_tax = (tax_on_income(81_000 + sold['spouse_rrsp_balance'], BRACKETS)
                - tax_on_income(81_000, BRACKETS))
    assert plan.tax_by_balance == pytest.approx(
        {'non_reg_balance': gain_tax, 'spouse_rrsp_balance': rrsp_tax}, abs=0.01)
    assert sum(plan.tax_by_balance.values()) == pytest.approx(
        plan.total_withdrawn - plan.net_delivered, abs=0.01)


def test_an_account_drawn_twice_adds_up_its_tax():
    """The RRSP first fills the bracket up to 54,345, then gives the rest."""
    plan = plan_drawdown_net(50_000, ['rrsp_bracket_fill', 'rrsp'], {'rrsp_balance': 1_000_000.0}, 0.0, 0.0, 0.0,
                             other_taxable_income=16_000.0, bracket_target=54_345.0, brackets=BRACKETS)
    sold = plan.total_withdrawn
    assert sold > 54_345 - 16_000
    assert plan.tax_by_balance == pytest.approx(
        {'rrsp_balance': tax_on_income(16_000 + sold, BRACKETS) - tax_on_income(16_000, BRACKETS)}, abs=0.01)


def cash_the_fhsa(net, **options):
    return plan_drawdown_net(
        net, ['fhsa'], {'fhsa_balance': 10_000.0, 'fhsa_spouse_balance': 90_000.0},
        0.0, 0.0, 0.0, brackets=BRACKETS, oas_clawback_threshold=95_323.0,
        per_member={'primary': {'other_taxable_income': 16_000.0},
                    'spouse': {'other_taxable_income': 81_000.0, 'oas_gross': OAS}}, **options)


def test_fhsa_money_is_taxed_on_its_owner_when_the_caller_says_so():
    """The first adult's 10,000 stays in their lowest bracket. The rest is the second adult's."""
    plan = cash_the_fhsa(30_000, fhsa_taxable=True)
    second = -plan.balance_deltas['fhsa_spouse_balance']
    assert plan.taxable_by_owner == pytest.approx({'primary': 10_000, 'spouse': second}, abs=0.01)
    assert plan.tax_by_balance == pytest.approx({
        'fhsa_balance': tax_on_income(26_000, BRACKETS) - tax_on_income(16_000, BRACKETS),
        'fhsa_spouse_balance': tax_on_income(81_000 + second, BRACKETS) - tax_on_income(81_000, BRACKETS),
    }, abs=0.01)
    assert plan.oas_clawback == pytest.approx(0.15 * (81_000 + OAS + second - 95_323), abs=0.01)
    assert plan.net_delivered - plan.oas_clawback == pytest.approx(30_000, abs=0.01)


def test_regression_fhsa_money_stays_tax_free_by_default():
    plan = cash_the_fhsa(30_000)
    assert (plan.total_withdrawn, plan.taxable_withdrawn, plan.oas_clawback) == (30_000, 0, 0)
