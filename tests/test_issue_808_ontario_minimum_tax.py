"""Issue #808: Ontario adds its own share to the federal minimum tax.

Worksheet ON428, line 72: 24.63% of the federal extra tax (T691, Part 5, line 11). Form
ON428, line 61540: 24.63% of the federal credit that comes back in a later year, up to
Ontario's own tax. Made-up adults, 2026 brackets.
"""

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
from countries.canada.amt import AMTCredit
from model_fidelity import active_approximations
from rule_registry import RULES, YearWorkingState
from test_issue_710_wire_amt import _amt_ctx
from test_issue_812_quebec_minimum_tax_credits import _config
from test_issue_823_property_sale_in_minimum_tax import TIME_STEPS, _run, _sale

SHARE = 0.2463


def _owner(pay):
    return {'family_members': [
        {'role': 'primary', 'id': 'primary', 'gross_income': pay, 'birth_year': 1980,
         'retirement_age': 65, 'cpp_monthly_estimated': 0}]}


def _rule(pay, gain=0.0, credit=0.0, pot=1_000_000.0, province='ontario'):
    ws = YearWorkingState(year=0)
    ws.new_nonreg_bal = ws.new_nonreg_acb = pot
    ws.property_gain_by_owner['primary'] = ws.sale_taxable_by_owner['primary'] = gain / 2
    opening = {'primary': (AMTCredit(year=2025, amount=credit),)} if credit else {}
    RULES['amt'](ws, _amt_ctx(
        config=_config(province), primary_retired=False, primary_income_pre=pay,
        primary_taxable_income=pay, amt_credit_opening=opening, qc_imr_credit_opening={}))
    return ws


@TIME_STEPS
def test_the_sale_of_a_property_owes_ontarios_share(time_step):
    """60,000 of pay and a gain of 600,000, against the same sale without the tax."""
    year = _run(time_step, rental=_sale(600_000.0), province='ontario', **_owner(60_000))[0]
    assert year.amt_surcharge > 0
    assert year.ontario_amt_surcharge == pytest.approx(SHARE * year.amt_surcharge)
    assert year.amt_net_charge == pytest.approx((1 + SHARE) * year.amt_surcharge)
    assert year.qc_imr_surcharge == 0


@TIME_STEPS
def test_it_comes_back_with_the_federal_credit(time_step):
    first, *later = _run(time_step, rental=_sale(600_000.0), province='ontario', years=6,
                         **_owner(60_000))
    assert first.ontario_amt_surcharge > 0
    assert sum(y.amt_credit_recovered for y in later) == pytest.approx(first.amt_surcharge)
    assert sum(y.ontario_amt_credit_recovered for y in later) == pytest.approx(
        first.ontario_amt_surcharge)
    for year in later:
        assert year.ontario_amt_credit_recovered == pytest.approx(
            SHARE * year.amt_credit_recovered)


def test_it_reaches_the_account():
    assert 1_000_000 - _rule(60_000, 600_000).new_nonreg_bal == pytest.approx(
        (1 + SHARE) * _rule(60_000, 600_000).amt_surcharge)
    assert _rule(120_000, credit=1_000).new_nonreg_bal == pytest.approx(1_001_246.30)


def test_ontarios_own_tax_is_never_the_limit():
    """Line 61540 stops at Ontario's tax. Even with a credit that covers all the federal
    room, the share stays below that tax at every pay."""
    brackets = [(0, 0.0505), (53_891, 0.0915), (107_785, 0.1116), (150_000, 0.1216),
                (220_000, 0.1316), (10**9, 0.0)]
    recovered = 0
    for pay in range(0, 400_000, 1_000):
        back = _rule(float(pay), credit=1_000_000).ontario_amt_credit_recovered
        tax = sum(rate * max(0, min(pay, top) - bottom)
                  for (bottom, rate), (top, _) in zip(brackets, brackets[1:]))
        assert back <= max(0.0, tax - 0.0505 * 12_989), pay
        recovered += back > 0
    assert recovered > 300


def test_only_the_share_that_was_paid_comes_back_later():
    paid = _rule(60_000, 600_000)
    short = _rule(60_000, 600_000, pot=1_000.0)
    owed = paid.amt_surcharge + paid.ontario_amt_surcharge
    assert short.amt_unfunded == pytest.approx(owed - 1_000)
    assert short.amt_credit_closing['primary'][0].amount == pytest.approx(
        1_000 / (1 + SHARE))


@pytest.mark.parametrize('province', ['quebec', 'ontario'])
def test_only_ontario_charges_it(province):
    year = _rule(60_000, 600_000, province=province)
    assert year.amt_surcharge > 0
    assert (year.ontario_amt_surcharge > 0) == (province == 'ontario')


@pytest.mark.parametrize('province, told', [('ontario', True), ('quebec', False)])
def test_the_report_says_that_the_surtax_is_missing(province, told):
    ids = {a.id for a in active_approximations({'tax': {'province': province}})}
    assert ('ontario_minimum_tax_without_surtax' in ids) == told
