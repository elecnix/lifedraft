"""Issue #696: the couple owes its declared share of each debt, and no more.

Every expected amount is calculated by hand in the test. The loans carry no
interest unless a test says otherwise. ``ca`` is the couple's child.
"""

import copy
from datetime import date

import pytest

import input_contract
import simulate
from calculator_household import START, accounts, both, config, household, money, run
from charge_limits import ChargeLimitExceededError
from contract_errors import ContractAdaptationError
from model_fidelity import FidelityContext, active_approximations
from objective import compute_after_tax_estate, objective_cfg
from next_action import (
    action_from_winning_decision, emergency_reserve_shortfall_actions, mortgage_renewal_actions,
)
from optimize import _cashout_for_ltv, structure_refinance_bases
from output_plugins import _situation_summary
from scenario_discovery import _discover_refinance_scenarios, _convert_refinance_scenarios
from scenario_overlay import (
    ScenarioOverlay, apply_ltv_overlay, apply_overlay, max_refinance_ltv,
)
from second_property_household import owed_at_the_start, second_property
from simulation import FamilySimulation

both_modes = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
HALF = {'joint': [{'person': 'p1', 'pct': 0.25}, {'person': 'p2', 'pct': 0.25},
                  {'person': 'ca', 'pct': 0.5}]}


def _mortgage(owner=None, balance=120_000, rate=0.0, years=10, **changes):
    """12,000 a year for ten years, on the home."""
    return {'id': 'home_loan', 'owner': owner or both(), 'kind': 'mortgage',
            'balance': money(balance), 'rate': rate, 'rate_type': 'fixed',
            'amortization': {'years': years, 'payment_monthly': balance / years / 12},
            'renewal_date': '2030-09-01', 'term_start_date': '2025-09-01',
            'collateral': 'principal_residence', **changes}


def _car(owner):
    """6,000 a year for four years."""
    return {'id': 'car', 'owner': owner, 'kind': 'car_loan', 'balance': money(24_000),
            'rate': 0.0, 'rate_type': 'fixed', 'collateral': None,
            'amortization': {'years': 4, 'payment_monthly': 500}}


def _line(owner=None, kind='heloc', drawn=0, limit=100_000,
          collateral='principal_residence'):
    line = {'id': 'line', 'owner': owner or both(), 'kind': kind,
            'balance': money(drawn), 'limit': limit, 'rate': 0.05,
            'rate_type': 'variable', 'collateral': collateral}
    if kind == 'heloc':
        line.update(readvanceable=True, capitalize_interest=False,
                    deductibility={'investment_portion': 0.0, 'personal_portion': 1.0})
    return line


def _mapped(*loans):
    return input_contract.to_internal_config(household(loans=loans))



# ── What the couple owes and pays ─────────────────────────────────────────

@both_modes
def test_the_couple_pays_half_of_a_mortgage_owed_half_by_a_child(time_step):
    """Half of 120,000 repaid over ten years: 6,000 a year on 60,000."""
    free = run(household(), time_step=time_step)
    half = run(household(loans=[_mortgage(HALF)]), time_step=time_step)
    for n, year in enumerate(range(START, START + 10), start=1):
        assert half[year].mortgage_balance == pytest.approx(60_000 - 6_000 * n, abs=0.01)
        assert half[year].debt_service - free[year].debt_service == pytest.approx(
            6_000, abs=0.01), year
        assert accounts(free[year]) - accounts(half[year]) == pytest.approx(
            6_000 * n, abs=0.01), year


@both_modes
@pytest.mark.parametrize('debt', [_mortgage('ca'), _car('ca'), _line('ca', drawn=30_000)],
                         ids=['mortgage', 'car', 'line'])
def test_a_debt_owed_only_by_a_child_changes_nothing(debt, time_step):
    free = run(household(), time_step=time_step)
    owed = run(household(loans=[debt]), time_step=time_step)
    for year in free:
        assert owed[year].total_debt == free[year].total_debt == 0
        assert owed[year].total_assets == free[year].total_assets


def test_a_shared_car_loan_counts_for_the_couples_quarter():
    quarter = {'joint': [{'person': 'p2', 'pct': 0.25}, {'person': 'ca', 'pct': 0.75}]}
    free, owed = run(household()), run(household(loans=[_car(quarter)]))
    assert owed[START].total_debt == pytest.approx(6_000 - 1_500)
    assert owed[START].debt_service - free[START].debt_service == pytest.approx(1_500)
    assert accounts(free[START + 5]) - accounts(owed[START + 5]) == pytest.approx(6_000)


@pytest.mark.parametrize('owner, expected', [('ca', 0), (HALF, 150_000), (None, 300_000)])
def test_a_cottages_mortgage_counts_for_the_borrowers_share(owner, expected):
    doc = household(second_property(bought=False),
                    loans=[owed_at_the_start(owner=owner)])
    owed = run(doc)[START].total_debt
    assert owed == pytest.approx(expected - 12_000 * expected / 300_000)


def test_the_child_s_part_of_a_sold_home_s_mortgage_is_not_repaid_by_the_couple():
    """Sold in 2031: the couple still owes 60,000 less six payments of 6,000."""
    def sold(*loans):
        doc = household(loans=loans)
        doc['properties'][0]['sale'] = {'year': 2031, 'selling_costs': 0}
        return run(doc)
    free, half = sold(), sold(_mortgage(HALF))
    assert half[2031].total_debt == 0
    assert accounts(free[2031]) - accounts(half[2031]) == pytest.approx(60_000)


def test_the_tax_and_cash_facts_of_a_shared_mortgage_follow_the_share():
    prop = _mapped(_mortgage(HALF, rate=0.05, deductible=True, cash_back={'amount': 3_000, 'clawback_rate': 0.5,
                                        'term_years': 5},
                             prepayment_privileges={
                                 'original_principal': 200_000, 'annual_lump_sum_pct': 0.1,
                                 'payment_increase_multiplier': 0.0,
                                 'penalty_mode': 'three_months_interest',
                                 'penalty_months_interest': 3,
                                 'penalty_rate_basis': 'contract'}))['property']
    assert prop['mortgage_balance'] == prop['deductible_mortgage_balance'] == 60_000
    assert prop['deductible_mortgage_interest'] == pytest.approx(3_000)
    assert prop['prepayment_privileges']['original_principal'] == 100_000


def test_interest_and_estate_follow_the_share():
    """120,000 at 6% over ten years, owed half by the child. Calculated by hand: the
    couple pays 666.12 a month for its half."""
    def results(*loans):
        cfg = config(household(loans=loans), years=5)
        years = FamilySimulation(cfg).run()
        return years, compute_after_tax_estate(years, objective_cfg(cfg)).net_estate
    free, free_estate = results()
    half, half_estate = results(_mortgage(HALF, rate=0.06, amortization={
        'years': 10, 'payment_monthly': 1_332.25}, renewal_date='2036-09-01'))
    paid = half[0].debt_service - free[0].debt_service
    assert half[0].mortgage_balance == pytest.approx(55_483.67, abs=0.01)
    assert paid == pytest.approx(7_993.48, abs=0.01)
    assert paid - (60_000 - half[0].mortgage_balance) == pytest.approx(3_477.14, abs=0.01)
    assert accounts(free[4]) - accounts(half[4]) == pytest.approx(39_967.38, abs=0.01)
    assert free_estate - half_estate == pytest.approx(74_422.97, abs=0.01)


# ── What the lender sees: the whole debt on the home ──────────────────────

def test_the_other_part_falls_on_the_signed_terms():
    prop = _mapped(_mortgage(HALF))['property']
    assert prop['home_debt_of_others'][:4] == pytest.approx([60_000, 54_000, 48_000, 42_000])
    assert prop['home_debt_of_others'][10:] == pytest.approx([0.0] * len(prop['home_debt_of_others'][10:]))


def test_a_couple_that_owes_everything_has_no_other_part():
    assert 'home_debt_of_others' not in _mapped(_mortgage(), _line())['property']


def test_a_shared_line_lends_what_nobody_has_drawn():
    """100,000 less the 40,000 drawn. The couple owes half of the 40,000."""
    prop = _mapped(_line(HALF, drawn=40_000))['property']
    assert prop['heloc_opening_balance'] == 20_000
    assert prop['margin_available'] == 60_000
    assert set(prop['home_debt_of_others']) == {20_000}


def test_a_line_only_a_child_can_use_counts_for_its_whole_limit():
    prop = _mapped(_mortgage(), _line('ca', drawn=10_000))['property']
    assert 'margin_available' not in prop
    assert set(prop['home_debt_of_others']) == {100_000}


def test_an_unsecured_shared_line_keeps_its_free_part():
    prop = _mapped(_line(HALF, 'line_of_credit', drawn=10_000, collateral=None))['property']
    assert prop['credit_facility_limit'] == 95_000
    assert 'home_debt_of_others' not in prop


def test_the_whole_debt_is_checked_against_the_home_when_the_document_loads():
    """440,000 and a 100,000 limit exceed 80% of 650,000, whoever owes them."""
    with pytest.raises(ContractAdaptationError, match='secured debt exceeds the charge'):
        _mapped(_mortgage(HALF, balance=440_000), _line())


def test_a_refinance_leaves_room_for_the_other_part():
    """80% of 650,000 is 520,000: the couple can add 400,000 to the 120,000 owed."""
    cfg = config(household(loans=[_mortgage(HALF)]))
    refinanced = apply_ltv_overlay(cfg, 0.8, refinance_amortization_years=25)
    assert refinanced.cash_out == pytest.approx(400_000)
    assert refinanced.mortgage_balance == pytest.approx(460_000)
    assert max_refinance_ltv(_mapped(_mortgage(HALF))) == 0.8


def test_the_yearly_readvance_leaves_room_for_the_other_part():
    """500,000 owed and a line of 20,000 fill the 80%. Each year both parts fall by
    20,000 at 0%, so the room is what both have repaid, not the couple's half alone."""
    doc = household(loans=[_mortgage(HALF, balance=500_000, years=25), _line(limit=20_000)])
    result = run(doc, use_readvanceable=True)[START]
    # 520,000 less 480,000 owed by both.
    assert result.readvance_room == pytest.approx(40_000)


def test_every_loan_to_value_counts_the_other_part():
    """120,000 of 650,000 is owed on the home, half of it by the couple."""
    cfg = _mapped(_mortgage(HALF), _line())
    whole = 120_000 / 650_000
    assert _cashout_for_ltv(cfg, 0.8) == pytest.approx(400_000)
    assert structure_refinance_bases(cfg)[0]['ltv'] == pytest.approx(whole)
    levels = {level['id']: level for level in _discover_refinance_scenarios(cfg)}
    assert levels['no_refinance']['ltv'] == pytest.approx(whole, abs=1e-4)
    assert levels['ltv_80pct']['cash_out'] == 400_000
    stated = _convert_refinance_scenarios([{'id': 'more', 'cash_out': 400_000}], cfg)
    assert stated[0]['ltv'] == pytest.approx(0.8)
    summary = _situation_summary(cfg)
    assert summary['mortgage_balance'] == 60_000
    assert summary['ltv_current'] == pytest.approx(whole)
    assert summary['max_cash_out'] == pytest.approx(400_000)
    refinanced = apply_overlay(cfg, ScenarioOverlay(
        label='more', cash_out=400_000, mortgage_rate=0.0, refinance_amortization_years=25))
    assert refinanced['property']['ltv_max'] == pytest.approx(0.8)
    assert refinanced['property']['mortgage_balance'] == 460_000


def test_a_refinance_past_the_whole_debt_is_refused_and_says_why():
    cfg = _mapped(_mortgage(HALF))
    with pytest.raises(ChargeLimitExceededError, match='60,000 that others owe on the home'):
        apply_overlay(cfg, ScenarioOverlay(
            label='too much', cash_out=430_000, mortgage_rate=0.0,
            refinance_amortization_years=25))


def test_the_simulate_command_counts_the_other_part():
    cfg = _mapped(_mortgage(HALF), _line())
    ltvs = {round(o.ltv, 4) for o in simulate.enumerate_overlays(cfg) if o.cash_out == 0}
    assert ltvs == {round(120_000 / 650_000, 4)}
    plans = simulate.build_all_overlays(cfg, simulate.discover_anchors(cfg))
    assert {round(p['overlay'].ltv, 4) for p in plans if not p['overlay'].cash_out} == ltvs


# ── What is refused, and what the report says ─────────────────────────────

STRUCTURE = {'id': 'split', 'label': 'Split loan', 'revolving_share': 0.5,
             'readvanceable': True, 'revolving_rate': 0.05, 'revolving_rate_type': 'variable'}


@pytest.mark.parametrize('owner, refused', [(HALF, True), (None, False)])
def test_a_declared_split_of_a_shared_loan_is_refused(owner, refused):
    doc = household(loans=[_mortgage(owner), _line()])
    doc['decisions']['mortgage']['structure_options'] = [STRUCTURE]
    if not refused:
        assert input_contract.to_internal_config(doc)['property']['structure_options']
        return
    with pytest.raises(ContractAdaptationError, match="'ca' owes part of 'home_loan'.*refinance_options"):
        input_contract.to_internal_config(doc)


@pytest.mark.parametrize('owner, message', [
    ({'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'ca', 'pct': 0.4}]}, 'add up to 0.9'),
    ({'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'p1', 'pct': 0.5}]}, "names 'p1' twice"),
    ({'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'stranger', 'pct': 0.5}]}, "'stranger'"),
    ('stranger', "'stranger'"),
])
def test_an_impossible_owner_is_refused(owner, message):
    with pytest.raises(ContractAdaptationError, match=message):
        _mapped(_car(owner))


def test_a_prepayment_of_someone_else_s_debt_is_refused():
    doc = household(loans=[_car('ca')])
    doc['decisions']['loan_prepayments'] = [
        {'id': 'early', 'target': 'car', 'amount': 1_000, 'on': '2027-01-01', 'source': 'savings'}]
    with pytest.raises(ContractAdaptationError, match="'car'.*owed only by 'ca'"):
        input_contract.to_internal_config(doc)


def test_the_report_says_whose_part_is_not_counted():
    cfg = _mapped(_mortgage(HALF), _car('ca'), _line(HALF, drawn=10_000))
    note = next(a for a in active_approximations(cfg) if a.id == 'debts_owed_by_others')
    text = ' '.join([note.detail, *note.findings_for(FidelityContext(cfg=cfg, objective_name=None))])
    assert "What 'ca' has drawn on 'line' stays the same every year" in text
    assert "Counts 50% of 'home_loan': your document says that 'ca' owes the rest." in text
    assert "Doesn't count 'car': your document says that 'ca' owes all of it." in text
    assert 'claim the whole debt from any one borrower' in text
    assert 'debts_owed_by_others' not in {
        a.id for a in active_approximations(_mapped(_mortgage(), _car('p1')))}


def test_the_report_names_a_line_that_only_a_child_can_use():
    """The couple owes nothing on it, yet it takes 100,000 of what they can borrow."""
    cfg = _mapped(_mortgage(), _line('ca'))
    note = next(a for a in active_approximations(cfg) if a.id == 'debts_owed_by_others')
    assert note.findings_for(FidelityContext(cfg=cfg, objective_name=None)) == [
        "Doesn't count 'line': your document says that 'ca' owes all of it.",
        "The whole limit of 'ca' on 'line' still lowers what you can borrow against the "
        "home."]


def test_a_reminder_stays_when_the_document_names_nobody():
    doc = household(loans=[_mortgage('ca')])
    del doc['decisions']['horizon']
    assert len(mortgage_renewal_actions(doc, date(2026, 7, 1))) == 1


def test_the_renewal_reminder_follows_the_borrowers():
    def reminders(owner):
        return mortgage_renewal_actions(household(loans=[_mortgage(owner)]), date(2026, 7, 1))
    assert reminders('ca') == mortgage_renewal_actions(
        household(loans=[_car('p1')]), date(2026, 7, 1)) == []
    assert "'ca' owes part of it" in reminders(HALF)[0].value_note
    assert 'owes part of it' not in reminders(None)[0].value_note


def test_the_document_itself_is_not_changed():
    doc = household(loans=[_mortgage(HALF), _car('ca')])
    before = copy.deepcopy(doc)
    input_contract.to_internal_config(doc)
    assert doc == before


@pytest.mark.xfail(strict=True, reason='#696: the yearly check of the 80% limit does not count '
                                       'the other owner yet. It waits for #725 and #745.')
def test_the_yearly_check_counts_the_other_part():
    from trajectory_invariants import check_total_secured_debt_within_charge
    doc = household(loans=[_mortgage(HALF, balance=600_000, years=25)])
    cfg = config(doc)
    results = list(run(doc).values())
    assert check_total_secured_debt_within_charge(
        results, {'house_value': cfg.house_value, 'start_year': START,
                  'home_debt_of_others': cfg.home_debt_of_others})


# ── A mortgage or a line that names no property ───────────────────────────

@pytest.mark.parametrize('named, unnamed', [
    (_mortgage('ca', balance=400_000), _mortgage(balance=400_000)),
    (_mortgage(), _mortgage(balance=200_000)),
    (_line(), _line()),
], ids=['a child\'s and the couple\'s', 'two of the couple\'s', 'two lines'])
def test_an_unnamed_debt_beside_one_on_the_home_is_refused(named, unnamed):
    """The program can't tell whether the second one is on the home too."""
    second = {**unnamed, 'id': 'second', 'collateral': None}
    with pytest.raises(ContractAdaptationError, match="'second' names no property.*`collateral`"):
        _mapped(named, second)


def test_a_single_debt_that_names_no_property_is_the_home_s():
    prop = _mapped({**_mortgage(HALF), 'collateral': None})['property']
    assert prop['mortgage_balance'] == prop['home_debt_of_others'][0] == 60_000


# ── The list of next actions ──────────────────────────────────────────────

def _reserve_gap(*loans):
    """What is missing from a reserve of one month, held in an empty account."""
    doc = household(loans=loans)
    doc['accounts'][0]['balance'] = money(0)
    doc['assumptions']['emergency_reserve'] = {
        'target_months': 1, 'held_in': doc['accounts'][0]['id']}
    action, = emergency_reserve_shortfall_actions(doc)
    return int(action.what.split('($')[1].split(' ')[0].replace(',', ''))


def test_the_reserve_covers_only_the_payments_the_couple_makes():
    """A month of the 1,000 a month: all of it, half, or none. A cottage's adds to it."""
    none = _reserve_gap()
    assert _reserve_gap(_mortgage()) - none == 1_000
    assert _reserve_gap(_mortgage(HALF)) - none == 500
    assert _reserve_gap(_mortgage('ca')) == none
    assert _reserve_gap(_mortgage('ca'), {**_mortgage(), 'id': 'second'}) - none == 1_000
    assert _reserve_gap(_mortgage(), {**_mortgage(), 'id': 'second'}) - none == 2_000


def test_a_mortgage_decision_is_due_when_the_couples_own_mortgage_renews():
    doc = household(loans=[
        _mortgage('ca', renewal_date='2027-01-01'),
        {**_mortgage(renewal_date='2029-01-01'), 'id': 'second'}])
    doc['decisions']['mortgage']['refinance_options'] = [{'id': 'more', 'label': 'Borrow more'}]
    action = action_from_winning_decision(
        doc, 'mortgage_refinance', 'more', value_note='Depends on the rate.')
    assert action.deadline == date(2029, 1, 1)
