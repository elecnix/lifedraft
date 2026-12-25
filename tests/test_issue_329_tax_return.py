"""Issue #329: the income tax of a household, one return for each adult.

Every expected amount is worked out from the official forms, not from the program:
- federal: return 5005-R and worksheet 5000-D1 (2024, 2025), T4127 January 2026
- Quebec: Schedule B of the TP-1 return (2024, 2025), form TP-1015.3 (2026-01)
- Ontario: form ON428 and worksheet 5006-D (2025), T4127 January 2026
"""
from dataclasses import replace

import pytest

from countries.canada.provinces.quebec.quebec_credits import quebec_age_amount_credit
from countries.canada.tax_return import Adult, TaxReturn
from countries.canada.withdrawal_tax import Income
from tax_data import TaxDataProvider


ABOUT_THE_ADULT = {'age', 'lives_alone', 'quebec_interest_allowed'}


def adult(**kw):
    """One adult and their income: 66 years old unless the test says otherwise."""
    about = {k: v for k, v in kw.items() if k in ABOUT_THE_ADULT}
    income = {k: v for k, v in kw.items() if k not in ABOUT_THE_ADULT}
    return Adult(**{'age': 66, **about}), Income(**income)


def returns(people, year=2026, province='quebec', provider=None):
    given = {} if provider is None else {'provider': provider}
    names = ['first', 'second', 'third'][:len(people)]
    tax = TaxReturn(year, province, {n: a for n, (a, _) in zip(names, people)}, **given)
    return list(tax.lines({n: i for n, (_, i) in zip(names, people)}).values())


def total(people, year=2026, province='quebec'):
    return sum(r.total_tax for r in returns(people, year, province))


# --- Quebec's retirement amount: 1.25 x the income, up to the maximum -------------

def test_the_quebec_retirement_amount_is_125_percent_of_a_small_pension():
    """Schedule B, 2025: line 8 x 1.25. A 1,000 pension gives 1,250, plus 3,906 for age."""
    got = quebec_age_amount_credit(20_000, 65, retirement_income=1_000, year=2025)
    assert got == pytest.approx((3_906 + 1_250) * 0.14, abs=0.01)


# --- One retired adult --------------------------------------------------------------

def test_the_cffp_retiree_who_lives_alone():
    """CFFP, "Prendre sa retraite à 65 ans sans conjoint", 2024: federal 2,554 less the
    421 abatement, Quebec 2,339. They round, so the total is 4,472 there and 4,471.14 here."""
    [r] = returns(
        [adult(age=65, qpp_cpp=8_900, oas=8_618, employer_pension=26_000,
               lives_alone=True)], 2024, 'quebec')
    assert r.net_income == r.taxable_income == 43_518
    assert r.federal_tax == pytest.approx(2_133, abs=1)
    assert r.provincial_tax == pytest.approx(2_339, abs=1)
    assert r.total_tax == pytest.approx(4_471.14, abs=0.01)


@pytest.mark.parametrize('lives_alone', [False, None])
def test_the_living_alone_amount_is_never_assumed(lives_alone):
    [r] = returns(
        [adult(age=65, qpp_cpp=8_900, oas=8_618, employer_pension=26_000,
               lives_alone=lives_alone)], 2024, 'quebec')
    assert r.total_tax == pytest.approx(4_760.80, abs=0.01)


def test_the_federal_age_amount_shrinks_with_income():
    """2026: 9,208 less 15% of net income above 46,432; nothing left at 107,819."""
    def credit(net):
        [r] = returns([adult(qpp_cpp=net)], 2026, 'ontario')
        return r.federal_credits
    assert credit(46_432) == pytest.approx((16_452 + 9_208) * 0.14, abs=0.01)
    assert credit(56_432) == pytest.approx((16_452 + 7_708) * 0.14, abs=0.01)
    assert credit(108_000) == pytest.approx(16_452 * 0.14, abs=0.01)


def test_below_65_there_is_no_age_amount_and_rrif_income_earns_no_federal_pension_amount():
    [young] = returns([adult(age=64, rrif_or_lif=10_000)], 2026, 'ontario')
    [old] = returns([adult(age=65, rrif_or_lif=10_000)], 2026, 'ontario')
    assert young.federal_credits == pytest.approx(16_452 * 0.14, abs=0.01)
    assert old.federal_credits == pytest.approx((16_452 + 9_208 + 2_000) * 0.14, abs=0.01)


def test_below_65_rrif_income_earns_the_quebec_retirement_amount():
    """Guide TP-1.G, line 122: RRIF and LIF amounts count, with no age condition."""
    [r] = returns([adult(age=60, rrif_or_lif=30_000)], 2026, 'quebec')
    assert r.provincial_credits == pytest.approx((18_952 + 3_541) * 0.14, abs=0.01)


def test_an_rrsp_earns_no_pension_amount():
    [r] = returns([adult(rrsp=30_000)], 2026, 'quebec')
    assert r.federal_credits == pytest.approx((16_452 + 9_208) * 0.14, abs=0.01)
    assert r.provincial_credits == pytest.approx((18_952 + 3_986) * 0.14, abs=0.01)


# --- Two retired adults --------------------------------------------------------------

def test_two_qpp_cpps_share_the_quebec_amounts_and_owe_nothing():
    """Case b. Fixed halves would leave 68.35 of Quebec tax for the first adult."""
    a, b = returns(
        [adult(qpp_cpp=23_308), adult(qpp_cpp=20_908)], 2026, 'quebec')
    assert (a.total_tax, b.total_tax) == (0, 0)


def test_two_employer_pensions():
    """Case c: federal 3,118.82 and 1,548.69, Quebec 7,121.72 for the two."""
    a, b = returns(
        [adult(qpp_cpp=23_308, employer_pension=30_000),
         adult(qpp_cpp=20_908, employer_pension=20_000)], 2026, 'quebec')
    assert a.federal_tax == pytest.approx(3_118.82, abs=0.01)
    assert b.federal_tax == pytest.approx(1_548.69, abs=0.01)
    assert a.provincial_tax + b.provincial_tax == pytest.approx(7_121.72, abs=0.01)


def test_small_rrsps_under_both_basic_amounts_owe_nothing():
    assert total([adult(age=60, rrsp=16_000)] * 2) == 0


def test_a_working_spouse_counts_in_the_quebec_reduction():
    retired = adult(qpp_cpp=30_000)
    alone, = returns([retired])
    both = returns([retired, adult(age=60, pay=80_000)])
    # 110,000 is 67,045 above the threshold: 18.75% of it removes the whole age amount.
    assert both[0].provincial_tax - alone.provincial_tax == pytest.approx(
        3_986 * 0.14, abs=0.01)


def test_a_working_spouse_uses_the_quebec_share_that_the_retired_one_leaves():
    """#797. The retired adult owes no Quebec tax: 18,000 is under the basic amount. Schedule B
    gives the couple 3,986 less 18.75% of (48,000 - 42,955), and the worker uses all of it."""
    retired, worker = returns([adult(qpp_cpp=18_000), adult(age=60, pay=30_000)])
    assert retired.provincial_tax == 0
    credit = 0.14 * (3_986 - 0.1875 * (48_000 - 42_955))
    assert worker.provincial_tax == pytest.approx(0.14 * (30_000 - 18_952) - credit, abs=0.01)


# --- OAS, interest, losses -----------------------------------------------------------

def test_oas_paid_back_is_deducted_from_income():
    """15% of net income above the threshold, before the deduction itself (line 23500)."""
    from countries.canada.retirement import get_oas_clawback_threshold
    limit = get_oas_clawback_threshold(2026)
    [r] = returns(
        [adult(oas=8_000, employer_pension=limit + 10_000 - 8_000)], 2026, 'quebec')
    assert r.net_income == limit + 10_000
    assert r.oas_repaid == pytest.approx(1_500)
    assert r.taxable_income == pytest.approx(limit + 8_500)


def test_oas_paid_back_never_exceeds_the_oas_received():
    [r] = returns([adult(oas=8_000, employer_pension=300_000)], 2026, 'quebec')
    assert r.oas_repaid == 8_000


def test_a_deduction_lowers_net_income_and_an_old_federal_loss_does_not():
    base = dict(oas=8_000, employer_pension=100_000)
    [deduction] = returns([adult(**base, other_deductions=5_000)], 2026, 'quebec')
    [loss] = returns([adult(**base, losses_carried_forward=5_000)], 2026, 'quebec')
    assert deduction.net_income == deduction.quebec_net_income == 103_000
    assert loss.net_income == loss.quebec_net_income == 108_000
    assert loss.oas_repaid - deduction.oas_repaid == pytest.approx(750)
    assert loss.taxable_income == pytest.approx(108_000 - loss.oas_repaid - 5_000)
    # The program keeps that loss for the federal return only.
    assert loss.quebec_taxable_income == pytest.approx(108_000 - loss.oas_repaid)


# --- Interest on an investment loan: Quebec limits it to investment income -----------

def _borrower(**kw):
    """69,500 of income, 1,500 of it from investments, and 6,000 of interest paid.
    Schedule N (TP-1.D.N 2025-12, line 40) puts the other 4,500 back into Quebec's income."""
    return adult(qpp_cpp=20_000, oas=8_000, employer_pension=40_000,
                 interest=1_500, interest_paid=6_000, **kw)


def test_interest_above_the_investment_income_gives_two_net_incomes():
    [r] = returns([_borrower(quebec_interest_allowed=1_500)], 2026, 'quebec')
    assert r.net_income == r.taxable_income == 63_500
    assert r.quebec_net_income == r.quebec_taxable_income == 68_000
    # Federal: 9,213.51 on the brackets, less 14% of 16,452 + 6,647.80 + 2,000, less 16.5%.
    assert r.federal_tax == pytest.approx(4_759.11, abs=0.01)
    # Quebec: 10,202.75 on the brackets, less 14% of 18,952 and of
    # 3,986 + 3,541 - 18.75% x (68,000 - 42,955).
    assert r.provincial_tax == pytest.approx(7_153.12, abs=0.01)


def test_interest_released_from_past_years_counts_in_quebec_only():
    [r] = returns([adult(employer_pension=40_000, quebec_interest_allowed=2_000)],
                          2026, 'quebec')
    assert (r.net_income, r.quebec_net_income) == (40_000, 38_000)


def test_quebec_refuses_interest_paid_without_its_own_amount():
    with pytest.raises(ValueError, match='quebec_interest_allowed'):
        returns([_borrower()], 2026, 'quebec')


def test_ontario_deducts_the_same_interest_as_the_federal_return():
    [r] = returns([_borrower()], 2026, 'ontario')
    assert r.net_income == 63_500
    assert r.quebec_net_income is None


# --- A year record that lacks an amount is refused, never read as zero ----------------

class _Without(TaxDataProvider):
    """The published figures, with one amount missing from one government's record."""

    def __init__(self, government, field):
        super().__init__()
        self.missing = (government, field)

    def _load_year(self, year, country, province):
        data = super()._load_year(year, country, province)
        government, field = self.missing
        return replace(data, **{field: 0.0}) if data.province == government else data


FEDERAL_FORM = ['basic_personal_amount', 'age_amount', 'age_amount_threshold',
                'age_amount_reduction_rate', 'pension_income_amount']
QUEBEC_FORM = ['basic_personal_amount', 'qc_age_amount', 'qc_living_alone_amount',
               'qc_retirement_income_amount', 'qc_age_credit_reduction_threshold',
               'qc_age_credit_reduction_rate', 'qc_non_refundable_credit_rate']


@pytest.mark.parametrize('government,field', [
    *(('federal', f) for f in FEDERAL_FORM + ['bpa_phaseout_threshold', 'bpa_phaseout_end',
                                              'bpa_minimum']),
    *(('ontario', f) for f in FEDERAL_FORM + ['on_surtax_threshold_1', 'on_surtax_rate_1',
                                              'on_surtax_threshold_2', 'on_surtax_rate_2']),
    *(('quebec', f) for f in QUEBEC_FORM),
])
def test_a_missing_amount_is_refused_by_name(government, field):
    province = 'quebec' if government == 'federal' else government
    with pytest.raises(ValueError, match=f'{government}.*2026.*{field}'):
        returns([adult(qpp_cpp=20_000)], 2026, province,
                        _Without(government, field))


# --- Ontario -------------------------------------------------------------------------

def test_an_ontario_retiree():
    """2026, 60,000 of which 20,000 is an employer pension. Provincial tax on the brackets
    3,280.47; credits 5.05% of 12,989 + 1,796 + (6,342 - 15% x 12,790) = 970.02."""
    [r] = returns(
        [adult(qpp_cpp=40_000, employer_pension=20_000)], 2026, 'ontario')
    assert r.provincial_credits == pytest.approx(970.02, abs=0.01)
    assert r.provincial_tax == pytest.approx(3_280.47 - 970.02, abs=0.02)


# --- Limits the caller relies on -------------------------------------------------------

def test_a_dollar_more_of_income_never_lowers_the_tax_by_more_than_the_stated_maximum():
    """Quebec's 1.25 factor: 1 more dollar of pension adds 1.25 x 14% = 17.5 cents of credit."""
    from countries.canada.tax_return import MAX_CASH_PER_DOLLAR
    assert MAX_CASH_PER_DOLLAR == pytest.approx(1 + 1.25 * 0.14)
    spouse = adult(qpp_cpp=27_000)  # the couple starts under Quebec's threshold
    worst = 0.0
    for income in range(0, 120_000, 500):
        for kind in ('rrif_or_lif', 'employer_pension', 'rrsp'):
            first = adult(qpp_cpp=15_000, **{kind: float(income)})
            more = adult(qpp_cpp=15_000, **{kind: income + 1.0})
            worst = min(worst, total([more, spouse]) - total([first, spouse]))
    assert worst >= -(MAX_CASH_PER_DOLLAR - 1) - 1e-9
    assert worst == pytest.approx(-0.175, abs=1e-6)


@pytest.mark.parametrize('field', ['pay', 'rent', 'qpp_cpp', 'oas', 'other_deductions',
                                   'quebec_interest_allowed'])
@pytest.mark.parametrize('amount', [-1.0, float('nan')])
def test_an_amount_below_zero_or_unknown_is_refused(field, amount):
    with pytest.raises(ValueError, match=f'{field} of first must be zero or more'):
        returns([adult(**{field: amount})])


def test_a_trace_left_by_a_subtraction_is_not_a_negative_amount():
    assert total([adult(qpp_cpp=0.1 + 0.2 - 0.3 - 1e-9, rrsp=40_000)]) > 0


def test_a_province_without_retirement_amounts_is_refused():
    with pytest.raises(ValueError, match='alberta'):
        returns([adult(qpp_cpp=20_000)], 2026, 'alberta')
