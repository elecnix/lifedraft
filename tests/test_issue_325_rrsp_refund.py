"""Issue #325: in a working year, an RRSP deduction saves what the return says.

By hand, for 30,000 of pay in Quebec in 2026: the federal tax reaches zero at 17,953
(16,452 + 1,501) and Quebec's at 18,952. A deduction is useful for 12,047 dollars, and saves
the whole tax of 2,955.01.
"""
import dataclasses
import random
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from countries.canada.adapter import CanadaAdapter  # noqa: E402
from countries.canada.tax_return import Adult, FiledYear, TaxReturn  # noqa: E402
from countries.canada.withdrawal_tax import Income  # noqa: E402
from rrsp_ledger import RRSPListLedger, lowest_taxed_floor  # noqa: E402
from rule_registry import RULES  # noqa: E402
from simulation import FamilySimulation  # noqa: E402
from simulation_config import SimulationConfig  # noqa: E402
from tax_calculator import deduction_value, useful_brackets  # noqa: E402
from tax_data import default_tax_provider  # noqa: E402


def _run(*adults, years=1, province='quebec', time_step='yearly', deduct_later=False,
         target=0.0, lira=0.0):
    """Each adult is ``(pay, RRSP money not deducted yet, other fields of the member)``.
    ``lira`` becomes the first adult's LIF in 2026, and pays its first minimum in 2027."""
    members = [{'role': role, 'id': role, 'birth_year': 1985, 'gross_income': pay,
                'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0,
                'rrsp_undeducted_contributions': waiting, **fields}
               for role, (pay, waiting, fields) in zip(('primary', 'spouse'), adults)]
    cfg = SimulationConfig(
        projection_years=years, house_value=0, mortgage_balance=0, mortgage_rate=0.0,
        amortization_years=25, margin_available=0, savings_rate=0.0, living_costs=0.0,
        start_year=2026, province=province, investment_return=0.0, salary_growth=0.0,
        time_step=time_step, family_members=members, children=[], frozen_brackets=True,
        deduct_later_bracket_target=target, lira_data={
            'balance': lira, 'birth_year': 1985, 'jurisdiction': 'quebec',
            'reference_rate': 0.06, 'conversion_year': 2026} if lira else {})
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg), deduct_later=deduct_later).run()


def _claimed(year):
    return sum(claim['amount'] for claim in year.deduction_claims)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_deduction_stops_where_no_tax_is_left_and_the_rest_waits(time_step):
    first, second = _run((30_000, 20_000, {}), years=2, time_step=time_step)
    assert first.rrsp_tax_savings == pytest.approx(2_955.01, abs=0.011)
    assert _claimed(first) == pytest.approx(12_047, abs=0.01)
    assert first.rrsp_deduction_carried_forward == pytest.approx(7_953, abs=0.01)
    # 7,953 less than 30,000 is above both amounts: 25.69 cents a dollar.
    assert second.rrsp_tax_savings == pytest.approx(7_953 * 0.2569, abs=0.011)
    assert second.rrsp_deduction_carried_forward == pytest.approx(0.0, abs=0.01)


def test_a_claim_that_the_household_fixed_stays_whole():
    fixed = {'rrsp_undeducted_claims': [{'year': 2026, 'amount': 20_000}],
             'rrsp_undeducted_contributed_on': '2025-06-30',
             'rrsp_undeducted_first_deduction_year': 2025}
    year, = _run((30_000, 20_000, fixed))
    assert _claimed(year) == 20_000
    assert year.rrsp_tax_savings == pytest.approx(2_955.01, abs=0.011)


@pytest.mark.parametrize('target, claimed', [
    (5_000.0, 12_047),   # never past the last useful dollar
    (25_000.0, 5_000),   # the household's own target
    (0.0, 12_047),       # without one, the bottom of the first bracket is under that point
])
def test_a_deduction_kept_for_later_never_goes_under_the_last_useful_dollar(target, claimed):
    year, = _run((30_000, 20_000, {}), deduct_later=True, target=target)
    assert _claimed(year) == pytest.approx(claimed, abs=0.01)
    assert year.deduction_advantage_vs_now == pytest.approx(0.0, abs=0.001)


def test_spreading_a_deduction_is_compared_with_the_return_of_the_first_year():
    """50,000 of pay: 15,000 a year above a target of 35,000 saves 25.69 cents a dollar. All
    in the first year, 45,000 would save the whole tax of 8,093.01."""
    last = _run((50_000, 45_000, {}), years=3, deduct_later=True, target=35_000.0)[-1]
    assert last.deduction_advantage_vs_now == pytest.approx(45_000 * 0.2569 - 8_093.01, abs=0.011)


def _filed(incomes, ages, province='quebec', provider=None):
    adults = {role: Adult(age) for role, age in zip(incomes, ages)}
    return FiledYear(TaxReturn(2026, province, adults, provider or default_tax_provider()),
                     incomes)


def _tax(filed, **deducted):
    """The tax of the household, straight from the return."""
    return sum(line.total_tax for line in filed.tax_return.lines({
        role: income._replace(other_deductions=income.other_deductions + deducted.get(role, 0.0))
        for role, income in filed.incomes.items()}).values())


def _two_claims(filed, waiting, first, second):
    """What the ledger claims and saves for each, the way the rule asks it."""
    ledger = RRSPListLedger()
    for role, amount in waiting.items():
        ledger.add_contribution(0, amount, role)
    deducted, saved = {}, {}
    for role in (first, second):
        pay = filed.incomes[role].pay
        scale = filed.scale(role, pay, deducted, waiting[role])
        claim = ledger.claim_useful_deductions(0, pay, useful_brackets(pay, scale), (role,))
        deducted[role], saved[role] = claim['amount'], claim['savings']
    return deducted, saved


def _tax_left(monkeypatch, *adults, **options):
    """For each year, what each adult still owes once the deduction and the credits are taken
    off, from the amounts that the yearly cash check adds up."""
    left, solvency = [], RULES['solvency']

    def spy(ws, ctx):
        refund = ws.rrsp_deduction_savings + ws.spouse_deduction_savings
        left.append(ctx.primary_tax_before + ctx.spouse_tax_before - refund
                    - ws.tuition_credit_applied_primary - ws.tuition_credit_applied_spouse
                    - ws.credits_applied_primary - ws.credits_applied_spouse
                    + ws.forced_withdrawal_tax)
        return solvency(ws, ctx)
    monkeypatch.setitem(RULES, 'solvency', spy)
    return left, _run(*adults, **options)


TUITION = {'tuition_by_year': {2026: 10_000.0}}
MEDICAL = {'credits_by_year': {2026: {'medical_expenses': 20_000.0}}}


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_tuition_waits_when_the_deduction_leaves_no_tax(monkeypatch, time_step):
    """30,000 of pay owes 2,955.01. A deduction of 20,000 takes it all, so the credit of 2,200
    (10,000 x 14%, and 10,000 x 8% in Quebec) is kept. The next year, 7,953 deducted at 25.69%
    leave 911.88, which the credit pays, and 1,288.12 waits."""
    left, (first, second) = _tax_left(
        monkeypatch, (30_000, 20_000, TUITION), years=2, time_step=time_step)
    assert left == pytest.approx([0.0, 0.0], abs=0.011)
    assert first.primary_tuition_carryforward == pytest.approx(2_200, abs=0.011)
    assert second.primary_tuition_carryforward == pytest.approx(1_288.12, abs=0.011)


def test_tuition_pays_only_what_the_deduction_leaves(monkeypatch):
    """5,000 deducted at 25.69% save 1,284.50 of the 2,955.01. The credit pays 1,670.51 of it,
    and 529.49 waits."""
    left, (year,) = _tax_left(monkeypatch, (30_000, 5_000, TUITION))
    assert left == pytest.approx([0.0], abs=0.011)
    assert year.primary_tuition_carryforward == pytest.approx(529.49, abs=0.011)


def test_a_medical_credit_never_gives_back_what_the_deduction_already_did(monkeypatch):
    """The part of this credit that nothing uses is lost: it doesn't come back in 2027."""
    left, (first, second) = _tax_left(monkeypatch, (30_000, 20_000, MEDICAL), years=2)
    assert left == pytest.approx([0.0, 911.88], abs=0.011)


def test_a_retired_deduction_never_books_a_credit_below_zero(monkeypatch):
    """This adult's only income is a pension, which the year's tax doesn't include yet. The
    deduction is worth something, and there is no credit to book, not even a negative one."""
    booked, solvency = [], RULES['solvency']

    def spy(ws, ctx):
        booked.append((ws.rrsp_deduction_savings, ws.tuition_credit_applied_primary))
        return solvency(ws, ctx)
    monkeypatch.setitem(RULES, 'solvency', spy)
    _run((0, 5_000, {'birth_year': 1956, 'retirement_age': 65, 'cpp_monthly_estimated': 1_300.0}))
    (saved, credit), = booked
    assert saved > 0 and credit == 0


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('credit', [
    {'tuition_by_year': {2027: 20_000.0}},
    {'credits_by_year': {2027: {'medical_expenses': 30_000.0}}}], ids=['tuition', 'medical'])
def test_a_credit_also_lowers_the_tax_on_a_workers_lif(monkeypatch, credit, time_step):
    """In 2027, a LIF adds 5,102.04 (250,000 / 49) to 30,000 of pay. At 25.69%, less Quebec's
    credit of 495.74 for retirement income (14% of 3,541), its tax is 814.97. With 5,000
    deducted, 2,955.01 - 1,284.50 + 814.97 is charged, and the credit pays it all."""
    fixed = {'rrsp_undeducted_claims': [{'year': 2027, 'amount': 5_000}], **credit}
    left, (_, second) = _tax_left(
        monkeypatch, (30_000, 5_000, fixed), years=2, time_step=time_step, lira=250_000)
    assert second.forced_withdrawal_tax == pytest.approx(814.97, abs=0.011)
    assert left[1] == pytest.approx(0.0, abs=0.011)
    if 'tuition_by_year' in credit:
        # 20,000 x 22% is 4,400, and 2,485.49 of it is used.
        assert second.primary_tuition_carryforward == pytest.approx(1_914.51, abs=0.02)


def _year_with_a_lif(monkeypatch, *adults, **options):
    """2027, the first year that the LIF pays its minimum: the working state and the context."""
    seen, solvency = [], RULES['solvency']

    def spy(ws, ctx):
        seen.append((ws, ctx))
        return solvency(ws, ctx)
    monkeypatch.setitem(RULES, 'solvency', spy)
    _run(*adults, years=2, **options)
    return seen[1]


def _charged_and_owed(ws, ctx):
    """The tax charged in the steps of the year, and the tax on a return of its final incomes."""
    charged = (ctx.primary_tax_before + ctx.spouse_tax_before - ws.rrsp_deduction_savings
               - ws.spouse_deduction_savings + ws.forced_withdrawal_tax)
    filed = ctx.allocations['_filed_year']
    final = {role: income._replace(
        rrif_or_lif=ws.lif_withdrawal if role == 'primary' else 0.0,
        other_deductions=income.other_deductions + ws.rrsp_deducted_by_owner.get(role, 0.0))
        for role, income in filed.incomes.items()}
    return charged, sum(line.total_tax for line in filed.tax_return.lines(final).values())


def _claims_in_2027(amount, **fields):
    return {'rrsp_undeducted_claims': [{'year': 2027, 'amount': amount}] if amount else [],
            **fields}


AGED_59 = (13_383, 13_797, _claims_in_2027(13_797, birth_year=1968, retirement_age=95))
AGED_73 = (23_636, 12_431, _claims_in_2027(12_431, birth_year=1954, retirement_age=95))


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('adults, lira', [
    ([(30_000, 0, {})], 250_000), ([(30_000, 5_000, _claims_in_2027(5_000))], 250_000),
    ([(56_000, 40_000, _claims_in_2027(40_000))], 250_000),
    ([(56_000, 45_000, _claims_in_2027(45_000))], 900_000),
    ([AGED_59, AGED_73], 900_000), ([AGED_73, AGED_59], 900_000)],
    ids=['no deduction', 'a small one', 'a large one', 'a large LIF', '59 and 73', '73 and 59'])
def test_a_workers_lif_is_charged_once_at_the_price_of_the_return(
        monkeypatch, adults, lira, time_step):
    ws, ctx = _year_with_a_lif(monkeypatch, *adults, lira=lira, time_step=time_step)
    assert ws.lif_withdrawal > 5_000
    charged, owed = _charged_and_owed(ws, ctx)
    assert charged == pytest.approx(owed, abs=0.011)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_what_a_lif_costs_the_other_spouse_is_charged_once(monkeypatch, time_step):
    """The LIF of the adult aged 59 takes away a credit of 558.04 that the one aged 73 used."""
    ws, _ = _year_with_a_lif(monkeypatch, AGED_59, AGED_73, lira=900_000, time_step=time_step)
    assert ws.forced_tax_by_owner['spouse'] == pytest.approx(558.04, abs=0.011)
    assert ws.forced_withdrawal_tax == pytest.approx(sum(ws.forced_tax_by_owner.values()))


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_retired_adult_keeps_todays_tax_on_a_lif(monkeypatch, time_step):
    """Until #329 taxes retired years with a return, their LIF is priced from the brackets."""
    pensioner = {'birth_year': 1958, 'retirement_age': 65, 'cpp_monthly_estimated': 0}
    ws, ctx = _year_with_a_lif(
        monkeypatch, (0, 0, {**pensioner, 'pension_income_annual': 40_000}), (30_000, 0, {}),
        lira=250_000, time_step=time_step)
    assert set(ctx.allocations['_filed_year'].incomes) == {'spouse'}
    assert ws.forced_tax_by_owner == {
        'primary': pytest.approx(ws.lif_withdrawal * 0.2569, abs=0.011), 'spouse': 0.0}
    monkeypatch.undo()
    # And a worker's LIF adds no tax to a retired spouse.
    ws, ctx = _year_with_a_lif(
        monkeypatch, (30_000, 0, {}), (0, 0, {**pensioner, 'pension_income_annual': 40_000}),
        lira=250_000, time_step=time_step)
    assert set(ctx.allocations['_filed_year'].incomes) == {'primary'}
    assert ws.forced_tax_by_owner['spouse'] == 0.0


def test_no_random_couple_of_workers_gets_back_more_than_it_owes(monkeypatch):
    """Workers only: a retired adult's tax of the year doesn't hold their pension yet (#329)."""
    rng = random.Random(3253)
    for household in range(400):
        adults = [(rng.uniform(0, 90_000), rng.uniform(1, 60_000), {
            'birth_year': rng.randint(1946, 2001), 'retirement_age': 95,
            'tuition_by_year': {2026: rng.uniform(0, 30_000)},
            'credits_by_year': {2026: {'medical_expenses': rng.uniform(0, 30_000)}}})
                  for _ in 'ab']
        with monkeypatch.context() as patch:
            left, _ = _tax_left(patch, *adults, years=2, lira=rng.choice([0, 900_000]))
        assert min(left) >= -0.02, household


def test_random_couples_save_what_their_two_returns_say():
    """The pay covers the income where the federal basic amount shrinks (181,440 to 258,482),
    Ontario's surtax, and workers of 65 and more, whose age credits shrink with income."""
    rng = random.Random(3250)
    moved = 0
    for household in range(400):
        province = rng.choice(['quebec', 'ontario'])
        incomes = {role: Income(pay=rng.choice([rng.uniform(0, 60_000), rng.uniform(0, 150_000),
                                                rng.uniform(170_000, 270_000)]))
                   for role in ('primary', 'spouse')}
        filed = _filed(incomes, [rng.randint(25, 80) for _ in incomes], province)
        waiting = {role: rng.uniform(1, 90_000) for role in incomes}
        # The rule picks the order. Here, both are tried.
        first, second = rng.sample(['primary', 'spouse'], 2)
        deducted, saved = _two_claims(filed, waiting, first, second)
        assert sum(saved.values()) == pytest.approx(
            _tax(filed) - _tax(filed, **deducted), abs=0.005), household
        before = {first: deducted[first]}
        assert saved[first] == pytest.approx(
            _tax(filed) - _tax(filed, **before), abs=0.005), household
        # Every price in the scale, not only its total.
        role, pay = second, incomes[second].pay
        scale = filed.scale(role, pay, before, waiting[role])
        for amount in (rng.uniform(0, min(pay, waiting[role])) for _ in range(20)):
            assert deduction_value(pay, amount, scale) == pytest.approx(
                _tax(filed, **before) - _tax(filed, **before, **{role: amount}),
                abs=0.005), household
        moved += abs(deduction_value(pay, deducted[role], filed.scale(role, pay, {}, pay))
                     - saved[role]) > 0.01
        # A dollar more would have saved nothing, or there was none left.
        for role, others in ((first, {}), (second, before)):
            if deducted[role] < min(waiting[role], incomes[role].pay) - 0.1:
                now = _tax(filed, **others, **{role: deducted[role]})
                assert now - _tax(filed, **others, **{role: deducted[role] + 0.05}) < 1e-4
    assert moved >= 5   # the first claim changed what the second one is worth


def test_swapping_the_two_adults_changes_nothing():
    """The lower income claims first, wherever the document puts that adult."""
    rng, order_matters = random.Random(3251), 0
    for household in range(200):
        # One couple in two has someone of 65 or more, who can share Quebec's credit.
        adults = [(rng.uniform(0, 120_000), rng.uniform(1, 60_000),
                   {'birth_year': rng.randint(1946, 1961 if who == household % 4 else 2001),
                    'retirement_age': 95}) for who in range(2)]
        (one,), (other,) = _run(*adults), _run(*adults[::-1])
        pay = {role: Income(pay=adult[0]) for role, adult in zip(('primary', 'spouse'), adults)}
        filed = _filed(pay, [2026 - adult[2]['birth_year'] for adult in adults])
        waiting = {role: adult[1] for role, adult in zip(('primary', 'spouse'), adults)}
        _, first = _two_claims(filed, waiting, 'primary', 'spouse')
        _, second = _two_claims(filed, waiting, 'spouse', 'primary')
        order_matters += abs(sum(first.values()) - sum(second.values())) > 0.01
        assert one.rrsp_tax_savings == pytest.approx(other.rrsp_tax_savings, abs=0.005), household
        assert _claimed(one) == pytest.approx(_claimed(other), abs=0.05), household
        assert one.rrsp_deduction_carried_forward == pytest.approx(
            other.rrsp_deduction_carried_forward, abs=0.05), household
    assert order_matters >= 10


def test_swapping_two_adults_who_differ_only_by_what_waits_changes_nothing():
    rng = random.Random(3252)
    for household in range(200):
        pay, who = rng.uniform(0, 80_000), {'birth_year': rng.randint(1946, 1965),
                                            'retirement_age': 95}
        adults = [(pay, rng.uniform(1, 80_000), who) for _ in 'ab']
        (one,), (other,) = _run(*adults), _run(*adults[::-1])
        assert one.rrsp_tax_savings == pytest.approx(other.rrsp_tax_savings, abs=0.005), household
        assert _claimed(one) == pytest.approx(_claimed(other), abs=0.05), household


def test_a_tax_that_jumps_is_refused_and_the_search_has_an_end():
    class Jump:
        adults = {'primary': Adult(40)}

        def share_a_credit(self, incomes):
            return False

        def tax_of_one(self, role, income):
            left = income.pay - income.other_deductions
            return 0.2 * left + (500.0 if left > 27_000 else 0.0)
    with pytest.raises(ValueError, match='of it, which no tax rule does'):
        FiledYear(Jump(), {'primary': Income(pay=30_000)}).scale('primary', 30_000, {}, 5_000)

    from countries.canada import tax_return
    with mock.patch.object(tax_return, '_MOST_DIVISIONS', 3), \
            pytest.raises(ValueError, match='no end of a tax band found'):
        FiledYear(Jump(), {'primary': Income(pay=30_000)}).scale('primary', 30_000, {}, 5_000)


def test_who_claims_first_changes_what_is_used_up():
    """One adult of 74 is paid 77,000 and one of 34 is paid 6,000, which isn't taxed. At 77,000
    the older one has no age credit left to raise, so the younger one's deduction saves nothing
    and waits. Once the older one has claimed 27,000, it would save 2.625 cents a dollar
    (18.75% of 14%), and the 6,000 would be used up for 157.50."""
    older = {'birth_year': 1952, 'retirement_age': 95}
    year, = _run((77_000, 27_000, older), (6_000, 49_500, {'birth_year': 1992}))
    assert _claimed(year) == pytest.approx(27_000, abs=0.01)
    assert year.rrsp_deduction_carried_forward == pytest.approx(49_500, abs=0.01)

    filed = _filed({'primary': Income(pay=77_000), 'spouse': Income(pay=6_000)}, [74, 34])
    waiting = {'primary': 27_000, 'spouse': 49_500}
    _, lower_first = _two_claims(filed, waiting, 'spouse', 'primary')
    claimed, higher_first = _two_claims(filed, waiting, 'primary', 'spouse')
    assert claimed['spouse'] == pytest.approx(6_000, abs=0.01)
    used_up_for = sum(higher_first.values()) - sum(lower_first.values())
    assert used_up_for == pytest.approx(157.50, abs=0.011)


def test_a_claim_that_ends_exactly_where_both_taxes_reach_zero():
    for more in (-0.01, 0.0, 0.01):
        filed = _filed({'primary': Income(pay=30_000)}, [41])
        scale = filed.scale('primary', 30_000, {}, 12_047 + more)
        assert deduction_value(30_000, 12_047 + more, scale) == pytest.approx(2_955.01, abs=0.011)
    scale = filed.scale('primary', 30_000, {}, 30_000)
    assert [round(band['min']) for band in scale] == [0, 17_953, 18_952, 30_000]
    assert [round(band['rate'], 6) for band in scale[:3]] == [0.0, 0.1169, 0.2569]


def test_the_bands_follow_the_return_when_the_law_changes():
    """With a federal basic amount of 20,000, the last useful dollar moves to 21,501."""
    class Changed:
        def __init__(self):
            self.real = default_tax_provider()

        def get_year_data(self, year, country, region):
            data = self.real.get_year_data(year, country, region)
            if region == 'federal':
                data = dataclasses.replace(data, basic_personal_amount=20_000.0)
            return data
    filed = _filed({'primary': Income(pay=30_000)}, [41], provider=Changed())
    scale = filed.scale('primary', 30_000, {}, 30_000)
    assert [round(band['min']) for band in scale] == [0, 18_952, 21_501, 30_000]
    assert lowest_taxed_floor(useful_brackets(30_000, scale)) == pytest.approx(18_952, abs=0.01)


def test_a_deduction_that_would_raise_the_tax_is_refused():
    class Upside:
        adults = {'primary': Adult(40)}

        def share_a_credit(self, incomes):
            return False

        def tax_of_one(self, role, income):
            return 1_000 + 0.1 * income.other_deductions
    with pytest.raises(ValueError, match='saves -10.0000% of it'):
        FiledYear(Upside(), {'primary': Income(pay=30_000)}).scale('primary', 30_000, {}, 5_000)


def test_a_claim_stops_at_the_first_band_that_saves_nothing():
    """A band of 100 dollars saves nothing, above one that saves a little."""
    scale = [{'min': 0, 'max': 500, 'rate': 0.03}, {'min': 500, 'max': 600, 'rate': 0.0},
             {'min': 600, 'max': 1_000, 'rate': 0.25}, {'min': 1_000, 'max': None, 'rate': 1.0}]
    assert lowest_taxed_floor(useful_brackets(1_000, scale)) == 600
    assert useful_brackets(1_000, scale[2:]) == scale[2:]


def test_the_schedule_report_prices_the_same_deduction():
    from deduction_schedule import best_deduction_schedule
    filed = _filed({'primary': Income(pay=30_000)}, [41])
    scale = useful_brackets(30_000, filed.scale('primary', 30_000, {}, 30_000))
    path = [{'income': 30_000, 'brackets': scale}] * 2
    best = best_deduction_schedule([{'amount': 20_000, 'available_from': 0}], path, 0.0)
    # 25.69 cents for every dollar over two years, and none in the band of 11.69 cents.
    assert best['tax_saved'] == pytest.approx(20_000 * 0.2569, abs=0.011)
    # A band worth more, under one worth less, can't be claimed alone.
    path = [{'income': 100, 'brackets': [{'min': 0, 'max': 50, 'rate': 0.4},
                                         {'min': 50, 'max': None, 'rate': 0.2}]},
            {'income': 100, 'brackets': [{'min': 0, 'max': None, 'rate': 0.25}]}]
    best = best_deduction_schedule([{'amount': 50, 'available_from': 0}], path, 0.0)
    assert best['tax_saved'] == pytest.approx(12.5)
