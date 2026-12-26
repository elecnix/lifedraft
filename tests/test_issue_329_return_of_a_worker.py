"""Issue #329: the same return for someone who works, compared with today's tax on pay.

Today's tax is ``compute_total_tax``, which the projection charges in working years. The
federal tax must be the same to the cent. The provincial tax must differ by two things that
today's tax leaves out (#325), and by nothing else: the basic amount, and Ontario's surtax.
"""
import random

import pytest

from countries.canada.provinces.ontario.ontario_credits import ontario_surtax
from countries.canada.retirement_transition import plan_drawdown_net
from countries.canada.tax_calc import compute_total_tax
from countries.canada.tax_return import MAX_CASH_PER_DOLLAR, Adult, TaxReturn
from countries.canada.withdrawal_tax import BracketTax, Income, Tax, added_tax
from tax_schedule import TaxSchedule

HOUSEHOLDS = 20_000
A_CENT = 0.005
CREDIT_RATE = {'quebec': 0.14, 'ontario': 0.0505}


def worker(age=45, **income):
    return TaxReturn(2026, 'quebec', {'primary': Adult(age)}).lines(
        {'primary': Income(**income)})['primary']


# --- Worked out from the forms ---------------------------------------------------------

def test_a_quebec_worker():
    """60,000 of pay in 2026.
    Federal: 14% of 58,523 + 20.5% of 1,477 = 8,496.01, less 14% of 16,452 + 1,501 = 2,513.42,
    less the 16.5% abatement. Quebec: 14% of 54,345 + 19% of 5,655 = 8,682.75, less 14% of 18,952."""
    r = worker(pay=60_000)
    assert r.federal_tax == pytest.approx((8_496.005 - 2_513.42) * 0.835, abs=0.01)
    assert r.provincial_tax == pytest.approx(8_682.75 - 2_653.28, abs=0.01)


def test_an_ontario_worker_who_pays_the_surtax():
    """150,000 of pay in 2026. 5.05% to 53,891, 9.15% to 107,785, 11.16% to 150,000:
    2,721.50 + 4,931.30 + 4,711.19 = 12,363.99, less 5.05% of 12,989 = 11,708.05.
    Surtax: 20% above 5,818 and 36% more above 7,446: 1,178.01 + 1,534.34."""
    [r] = TaxReturn(2026, 'ontario', {'a': Adult(45)}).lines({'a': Income(pay=150_000)}).values()
    assert r.provincial_tax == pytest.approx(11_708.05 + 1_178.01 + 1_534.34, abs=0.05)


@pytest.mark.parametrize('pay', [10_000, 16_000])
def test_pay_under_both_basic_amounts_owes_nothing(pay):
    """The first line of the table in #325: today, 10,000 of pay owes 1,400 to Quebec."""
    assert worker(pay=pay).total_tax == 0
    assert compute_total_tax(pay, pay, year=2026)['breakdown']['provincial_tax'] == 0.14 * pay


def test_the_employment_credit_is_for_pay_only():
    """Line 31260: 14% of 1,501. Self-employment and rent don't earn it."""
    credit = worker(pay=50_000).federal_credits
    for kind in ('self_employment', 'rent', 'interest'):
        assert credit - worker(**{kind: 50_000}).federal_credits == pytest.approx(210.14)
    assert worker(pay=1_000, rent=49_000).federal_credits == pytest.approx(0.14 * (16_452 + 1_000))


def test_a_worker_of_67_gets_the_age_amounts_and_one_of_60_none():
    """At 40,000, under every threshold: 14% of 9,208 federally, and of 3,986 in Quebec."""
    old, young = worker(67, pay=40_000), worker(60, pay=40_000)
    assert old.federal_credits - young.federal_credits == pytest.approx(0.14 * 9_208)
    assert old.provincial_credits - young.provincial_credits == pytest.approx(0.14 * 3_986)
    assert young.provincial_credits == pytest.approx(0.14 * 18_952)


# --- Against today's tax ----------------------------------------------------------------

def _an_income(rng, edges):
    """Often within 50 dollars of a limit of the tables, otherwise anywhere up to 400,000."""
    if rng.random() < 0.4:
        return max(0.0, rng.choice(edges) + rng.uniform(-50, 50))
    return rng.choice([rng.uniform(0, 30_000), rng.uniform(0, 150_000), rng.uniform(0, 400_000)])


def _split(rng, total):
    """``total`` as pay, self-employment, rent and loan interest, some of them zero."""
    kinds = rng.sample(['pay', 'self_employment', 'rent', 'interest'], rng.randint(1, 4))
    cuts = sorted(rng.uniform(0, total) for _ in kinds[1:])
    return dict(zip(kinds, (b - a for a, b in zip([0.0] + cuts, cuts + [total]))))


def test_random_workers_owe_todays_tax_less_what_325_leaves_out():
    rng = random.Random(329)
    seen = {'one adult': 0, 'two adults': 0, 'surtax': 0, 'no provincial tax': 0,
            'interest': 0, 'frozen': 0, 'quebec': 0, 'ontario': 0}
    for _ in range(HOUSEHOLDS):
        province = rng.choice(['quebec', 'ontario'])
        schedule = TaxSchedule(province, rng.choice([2025, 2026]), rng.random() < 0.3,
                               rng.choice([0.0, 0.02, 0.035]))
        year = schedule.tax_year(schedule.start_year + rng.randint(0, 40))
        federal = schedule.provider.get_year_data(year, 'canada', 'federal')
        regional = schedule.provider.get_year_data(year, 'canada', province)
        edges = [b.min_income for b in federal.federal_brackets + regional.provincial_brackets]
        edges += [federal.basic_personal_amount, federal.bpa_phaseout_threshold,
                  federal.bpa_phaseout_end, regional.basic_personal_amount]
        adults, incomes, taxable = {}, {}, {}
        for role in ['primary', 'spouse'][:rng.randint(1, 2)]:
            total = _an_income(rng, edges)
            paid = rng.uniform(0, total) if rng.random() < 0.3 else 0.0
            # Today, both governments deduct the interest of a private loan in full.
            adults[role] = Adult(rng.randint(18, 64), quebec_interest_allowed=paid)
            incomes[role] = Income(interest_paid=paid, **_split(rng, total))
            taxable[role] = total - paid
            seen['interest'] += paid > 0
        tax = TaxReturn(year, province, adults, schedule.provider)
        role = rng.choice(list(adults))
        tax.lines({**incomes, role: incomes[role].plus('rrsp', rng.uniform(1, 50_000))})
        lines = tax.lines(incomes)  # the other adult's part is remembered
        assert lines == TaxReturn(year, province, adults, schedule.provider).lines(incomes)
        for role, got in lines.items():
            i = incomes[role]
            today = compute_total_tax(
                taxable[role], employment_income=i.pay, self_employment_income=i.self_employment,
                year=year, province=province, provider=schedule.provider)['breakdown']
            where = f'{province} {year} {schedule} {i}'
            assert abs(got.federal_tax - today['federal_after_credits']) < A_CENT, where
            expected = max(0.0, today['provincial_tax']
                           - CREDIT_RATE[province] * regional.basic_personal_amount)
            if province == 'ontario':
                surtax = ontario_surtax(expected, year, schedule.provider)
                seen['surtax'] += surtax > 0
                expected += surtax
            assert abs(got.provincial_tax - expected) < A_CENT, where
            seen['no provincial tax'] += expected == 0
        seen['two adults' if len(adults) == 2 else 'one adult'] += 1
        seen['frozen'] += schedule.frozen
        seen[province] += 1
    assert min(seen.values()) > HOUSEHOLDS / 20, seen


def test_every_amount_follows_indexation():
    """2060 with 3% a year: with every amount and every limit 1.03^34 times as large, the tax
    is too. The 2,000 federal pension amount isn't indexed, so nobody here has an employer
    pension."""
    growth = 1.03 ** 34
    late = TaxSchedule('quebec', 2026, False, 0.03)
    adults = {'primary': Adult(67), 'spouse': Adult(70)}
    for scale in (0.3, 1.0, 2.5):
        incomes = {'primary': Income(pay=60_000 * scale), 'spouse': Income(qpp_cpp=25_000 * scale)}
        then = {role: Income(*(amount * growth for amount in i)) for role, i in incomes.items()}
        now = TaxReturn(2026, 'quebec', adults).lines(incomes)
        later = TaxReturn(2060, 'quebec', adults, late.provider).lines(then)
        for role in adults:
            assert later[role].federal_credits == pytest.approx(now[role].federal_credits * growth, abs=0.1)
            assert later[role].total_tax == pytest.approx(now[role].total_tax * growth, abs=0.1)


# --- As the price of a sale --------------------------------------------------------------

def test_a_dollar_more_beside_a_worker_never_brings_more_than_the_stated_cash():
    """The retired adult's pension earns Quebec's amount at 1.25, and the worker uses it. At
    24,000 of pay, the worker still owes Quebec tax and the couple is under the reduction."""
    tax = TaxReturn(2026, 'quebec', {'primary': Adult(66), 'spouse': Adult(50)})
    assert tax.most_cash_per_dollar == MAX_CASH_PER_DOLLAR

    def owed(pension, pay):
        return sum(t.income_tax + t.oas_given_back for t in tax(
            {'primary': Income(qpp_cpp=8_000, oas=8_000, rrif_or_lif=pension),
             'spouse': Income(pay=pay)}).values())
    changes = [owed(p + 1.0, pay) - owed(p, pay)
               for p in range(0, 120_000, 400) for pay in (20_000, 24_000, 60_000)]
    assert min(changes) == pytest.approx(1 - MAX_CASH_PER_DOLLAR, abs=1e-6)


def test_the_planner_sells_the_right_amount_with_this_return():
    """The couple needs 30,000 after tax from the retired adult's RRIF. The amount withdrawn,
    less what it adds to the tax of the two, must be 30,000."""
    tax = TaxReturn(2026, 'quebec', {'primary': Adult(72), 'spouse': Adult(60)})
    before = {'primary': Income(qpp_cpp=12_000, oas=8_900), 'spouse': Income(pay=55_000)}
    plan = plan_drawdown_net(30_000, ['rrsp'], {'rrsp_balance': 400_000}, 0, 0, tax, before,
                             rrif_owners=frozenset({'primary'}))
    withdrawn = plan.income_added['primary'].rrif_or_lif
    after = {**before, 'primary': before['primary'].plus('rrif_or_lif', withdrawn)}
    cost = sum(t.income_tax + t.oas_given_back for t in added_tax(tax, before, after).values())
    assert withdrawn - cost == pytest.approx(30_000, abs=0.01)
    assert cost > 0


def test_the_price_of_a_sale_uses_the_same_tax_and_oas_as_the_lines():
    tax = TaxReturn(2026, 'quebec', {'primary': Adult(70)})
    incomes = {'primary': Income(qpp_cpp=100_000, oas=8_900)}
    lines = tax.lines(incomes)['primary']
    assert tax(incomes)['primary'] == Tax(lines.total_tax, lines.oas_repaid)
    assert lines.oas_repaid > 0


def test_the_callers_own_oas_threshold_is_used():
    """15% of (100,000 + 8,900 - 80,000), and 15% of the same net income over 105,000."""
    def repaid(threshold):
        return TaxReturn(2026, 'quebec', {'a': Adult(70)}, oas_threshold=threshold).lines(
            {'a': Income(qpp_cpp=100_000, oas=8_900)})['a'].oas_repaid
    assert repaid(80_000) == pytest.approx(0.15 * 28_900)
    assert repaid(105_000) == pytest.approx(0.15 * 3_900)


def test_the_share_that_nobody_needs_shows_as_unused_by_the_first_adult():
    """Two adults of 70 with 10,000 each owe nothing, so the whole credit of 14% of 2 x 3,986
    is left, beside each adult's unused basic amount."""
    first, second = TaxReturn(2026, 'quebec', {'a': Adult(70), 'b': Adult(70)}).lines(
        {'a': Income(qpp_cpp=10_000), 'b': Income(qpp_cpp=10_000)}).values()
    basic = 0.14 * (18_952 - 10_000)
    assert first.unused_provincial_credits == pytest.approx(basic + 0.14 * 2 * 3_986)
    assert second.unused_provincial_credits == pytest.approx(basic)


@pytest.mark.parametrize('kind', ['self_employment', 'rent', 'interest'])
def test_todays_tax_counts_the_new_kinds_of_income(kind):
    today = BracketTax(2026, [{'min': 0, 'max': 0, 'rate': 0.4}])
    assert today({'a': Income(**{kind: 1_000})})['a'].income_tax == 400
    assert today({'a': Income(**{kind: 1_000}, other_deductions=250)})['a'].income_tax == 300


# --- Worked out by hand from the official figures of 2026 -----------------------------------

#: Province, adults, incomes, then the federal and the provincial tax of each adult. A reviewer
#: worked them out from CRA's and Finances Québec's documents, without the program's answers,
#: except the last one. Each of their lines is rounded to the cent.
_BY_HAND = {
    'both work': ('quebec', [Adult(45), Adult(43)],
                  [Income(pay=60_000), Income(pay=14_000)], [(4_995.46, 6_029.47), (0, 0)]),
    'a worker of 67': ('quebec', [Adult(67), Adult(60)],
                       [Income(pay=30_000, oas=8_900, qpp_cpp=9_000), Income(pay=52_000)],
                       [(2_450.13, 4_052.72), (3_980.09, 4_626.72)]),
    'OAS repaid': ('quebec', [Adult(72), Adult(70)],
                   [Income(oas=9_000, qpp_cpp=14_000, rrif_or_lif=95_000),
                    Income(oas=9_000, qpp_cpp=6_000, employer_pension=8_000)],
                   [(14_283.02, 16_699.10), (0, 566.72)]),
    'alone': ('quebec', [Adult(66, lives_alone=True)],
              [Income(oas=8_900, qpp_cpp=10_000, employer_pension=25_000, taxable_gains=6_000)],
              [(2_660.67, 3_157.17)]),
    'interest and rent': ('quebec', [Adult(50, quebec_interest_allowed=3_000), Adult(48)],
                          [Income(pay=130_000, interest=3_000, interest_paid=9_000),
                           Income(self_employment=40_000, rent=7_000)],
                          [(16_270.07, 20_395.47), (3_571.06, 3_926.72)]),
    'Ontario, one works': ('ontario', [Adult(52), Adult(68)],
                           [Income(pay=165_000), Income(oas=8_900, qpp_cpp=12_000, rrsp=20_000)],
                           [(30_145.11, 17_265.84), (2_133.60, 1_089.23)]),
    'Ontario, an old loss': ('ontario', [Adult(71), Adult(66)],
                             [Income(oas=9_000, qpp_cpp=15_000, rrif_or_lif=110_000,
                                     losses_carried_forward=10_000),
                              Income(oas=8_900, employer_pension=30_000)],
                             [(17_906.85, 8_742.39), (1_573.60, 897.54)]),
    'a worker of 69 with a gain': ('quebec', [Adult(66), Adult(69)],
                                   [Income(oas=8_900, qpp_cpp=3_000, rrif_or_lif=2_000),
                                    Income(pay=45_000, oas=9_000, taxable_gains=60_000)],
                                   [(0, 0), (13_759.36, 15_883.10)]),
    'the worker uses the shared credit': ('quebec', [Adult(68), Adult(60)],
                                          [Income(oas=8_900, qpp_cpp=1_100), Income(pay=30_000)],
                                          [(0, 0), (1_408.29, 988.68)]),
    'the second one uses it': ('quebec', [Adult(70), Adult(66)],
                               [Income(oas=9_000, rrif_or_lif=3_000),
                                Income(oas=8_900, employer_pension=26_000)],
                               [(0, 0), (846.36, 228.72)]),
    # The credit is worth 14% x (15,054 - 18.75% x (53,000 - 42,955)) = 1,843.88. The first one
    # needs 566.72, and the rest lowers the second one's 1,546.72. Federal: 327.60 x 83.5%.
    'both use it and it runs out': ('quebec', [Adult(72), Adult(71)],
                                    [Income(oas=9_000, qpp_cpp=6_000, rrif_or_lif=8_000),
                                     Income(oas=9_000, qpp_cpp=8_000, employer_pension=13_000)],
                                    [(0, 0), (273.55, 269.56)]),
}


@pytest.mark.parametrize('case', _BY_HAND)
def test_the_tax_is_the_one_worked_out_by_hand(case):
    province, adults, incomes, expected = _BY_HAND[case]
    names = ['a', 'b'][:len(adults)]
    lines = TaxReturn(2026, province, dict(zip(names, adults))).lines(dict(zip(names, incomes)))
    assert [(line.federal_tax, line.provincial_tax) for line in lines.values()] == [
        pytest.approx(pair, abs=0.011) for pair in expected]


# --- What one return remembers ------------------------------------------------------------

def _return_of(province):
    interest = {'quebec_interest_allowed': 1_000.0}
    return TaxReturn(2026, province, {'primary': Adult(70, **interest), 'spouse': Adult(50, **interest)})


#: Every kind of income at once, so that a change of any field changes the tax.
_BEFORE = {'primary': Income(*[9_000.0 + n for n in range(len(Income._fields))]),
           'spouse': Income(*[7_000.0 + n for n in range(len(Income._fields))])}


@pytest.mark.parametrize('province', ['quebec', 'ontario'])
@pytest.mark.parametrize('role', ['primary', 'spouse'])
@pytest.mark.parametrize('name', Income._fields)
def test_a_change_of_any_field_gives_the_answer_of_a_fresh_return(name, role, province):
    """``_fields`` holds a kind of income added later too."""
    used = _return_of(province)
    before = used.lines(_BEFORE)
    for change in (1e-9, 0.01, 5_000.0):
        after = {**_BEFORE, role: _BEFORE[role]._replace(
            **{name: getattr(_BEFORE[role], name) + change})}
        assert used.lines(after) == _return_of(province).lines(after)
    assert used.lines(after) != before
    assert used.lines(_BEFORE) == before == _return_of(province).lines(_BEFORE)


def test_a_caller_cannot_change_what_a_return_remembers():
    tax = _return_of('quebec')
    first = tax.lines(_BEFORE)
    expected = dict(first)
    first.clear()
    assert tax.lines(_BEFORE) == expected


def test_a_caller_that_changes_its_adults_later_does_not_change_the_return():
    adults = {'a': Adult(70)}
    tax, pension = TaxReturn(2026, 'ontario', adults), {'a': Income(employer_pension=40_000.0)}
    before = tax.lines(pension)
    adults['a'] = Adult(50)
    more = {'a': Income(employer_pension=41_000.0)}
    assert tax.lines(pension) == before
    assert tax.lines(more) == TaxReturn(2026, 'ontario', {'a': Adult(70)}).lines(more)
    with pytest.raises(TypeError):
        tax.adults['a'] = Adult(50)


def test_two_adults_with_the_same_income_keep_their_own_returns():
    """70 and 50 years old: only the first one has the age amount."""
    same = Income(rrsp=40_000.0)
    lines = _return_of('ontario').lines({'primary': same, 'spouse': same})
    assert lines['primary'].federal_credits - lines['spouse'].federal_credits == pytest.approx(
        0.14 * 9_208)


def test_a_return_remembers_nothing_from_another_one():
    one = TaxReturn(2026, 'quebec', {'a': Adult(50)})
    one.lines({'a': Income(pay=50_000.0)})
    other = TaxReturn(2025, 'quebec', {'a': Adult(50)})
    assert other._answers == {} and other._own_parts == {}
    assert other.lines({'a': Income(pay=50_000.0)}) != one.lines({'a': Income(pay=50_000.0)})


def test_the_total_that_prices_a_sale_is_the_total_of_the_lines():
    """Random couples: each question goes to a new return, so neither answer is a memory."""
    rng = random.Random(329)
    for _ in range(500):
        province = rng.choice(['quebec', 'ontario'])
        adults = {role: Adult(rng.randint(20, 90)) for role in ('primary', 'spouse')}
        incomes = {role: Income(**{kind: rng.choice([0.0, rng.uniform(0, 90_000)]) for kind in (
            'pay', 'rent', 'qpp_cpp', 'oas', 'rrsp', 'rrif_or_lif', 'taxable_gains',
            'other_deductions')}) for role in adults}
        total = TaxReturn(2026, province, adults)(incomes)
        lines = TaxReturn(2026, province, adults).lines(incomes)
        assert total == {role: (line.total_tax, line.oas_repaid) for role, line in lines.items()}


def test_the_incomes_must_be_those_of_the_adults():
    with pytest.raises(ValueError, match='primary'):
        TaxReturn(2026, 'quebec', {'primary': Adult(50)}).lines({'spouse': Income(pay=1)})
