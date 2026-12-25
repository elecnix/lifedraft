"""The delay of an RRSP deduction ends in the first adult's last year of pay, and what still waits at death comes off
the last return (#869).

A plan that waits used to keep its threshold for ever, so a deduction could still wait when the pay stopped, and
nothing used it at death. Every amount is invented, and worked out here from the brackets.
"""
import copy

import pytest

from countries.canada.estate import EstatePlan, compute_estate, couple_terminal_returns
from deduction_schedule import render_deduction_schedule, summarize_deduction_schedule
from input_contract import to_internal_config
from model_fidelity import FidelityContext, active_approximations
from objective import compute_after_tax_estate, compute_net_benefit, objective_cfg
from rules_contributions import summarize_rrsp_deduction_carry_forward, worst_rrsp_deduction_carry_forward
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from tax_data import default_tax_provider
from test_tutorial_documents import DOCUMENTS
from test_issue_691_emergency_sale_tax import MODES, retired, tax, working

THRESHOLD = 100_000


def life(mode, count, members, *, spending=0, wait=True, **config):
    """``count`` years from 2026, with nothing growing. ``wait`` keeps the first adult's income at the threshold."""
    config = SimulationConfig(**{
        'projection_years': count, 'start_year': 2026, 'investment_return': 0.0, 'inflation': 0.0, 'salary_growth': 0.0,
        'frozen_brackets': True, 'house_value': 0, 'mortgage_balance': 0, 'mortgage_rate': 0.05,
        'amortization_years': 25, 'margin_available': 0, 'children': [], 'time_step': mode, 'savings_rate': 0.0,
        'non_reg_yield_rate': 0.0, 'deduct_later_bracket_target': THRESHOLD, 'family_members': members,
        'retirement_data': {'spending_target': spending, 'oas_annual_max': 0, 'drawdown_order': ['rrsp']}, **config})
    return FamilySimulation(config, deduct_later=wait).run(), config


def claims(years):
    return [pytest.approx(sum(claim['amount'] for claim in year.deduction_claims), abs=0.01) for year in years]


def paid(pay, waiting, role='primary', **more):
    """Paid until 2027, retired at 65 in 2028, with this much never deducted."""
    return working(role, pay, **{'birth_year': 1963, 'rrsp_undeducted_contributions': waiting, **more})


# --- the last year of pay ---


@MODES
def test_the_last_year_of_pay_claims_what_waits(mode):
    years, _ = life(mode, 3, [paid(110_000, 30_000)])
    assert claims(years) == [10_000, 20_000, 0]
    assert years[1].rrsp_tax_savings == pytest.approx(tax(90_000, 20_000), abs=0.01)


@MODES
@pytest.mark.parametrize('pay', [110_000, 30_000])
def test_from_then_on_both_plans_claim_the_same(mode, pay):
    """The last year of pay comes first here, and 60,000 waits. With 30,000 of pay, half is left for the withdrawals."""
    member = paid(pay, 60_000, birth_year=1962, rrsp_balance=100_000)
    (waits, _), (now, _) = (life(mode, 4, [member], spending=20_000, wait=wait) for wait in (True, False))
    assert claims(waits) == [sum(claim['amount'] for claim in year.deduction_claims) for year in now]
    assert [year.rrsp_tax_savings for year in waits] == pytest.approx([year.rrsp_tax_savings for year in now])
    assert waits[-1].total_assets == pytest.approx(now[-1].total_assets, abs=0.01)
    assert claims(waits)[0] == min(pay, 60_000)


@MODES
def test_pay_that_ends_before_retirement_ends_the_delay(mode):
    member = paid(110_000, 30_000, birth_year=1980, income_stops=[{'amount': 110_000, 'to': '2027-01-01'}])
    years, _ = life(mode, 3, [member])
    assert claims(years) == [30_000, 0, 0]


@MODES
def test_a_later_part_time_job_is_still_pay(mode):
    """No pay in 2027, then 25,000 in 2028. The delay ends in 2028, not in 2026."""
    member = paid(110_000, 30_000, birth_year=1980, income_stops=[{'amount': 110_000, 'to': '2027-01-01'}],
                  income_segments=[{'kind': 'employment', 'amount': 25_000, 'from': '2028-01-01', 'to': '2029-01-01'}])
    years, _ = life(mode, 4, [member])
    assert claims(years) == [10_000, 0, 20_000, 0]


@MODES
def test_only_the_first_adults_last_year_counts(mode):
    """The second adult never waits, and their retirement in 2027 doesn't end the first adult's delay."""
    second = paid(50_000, 20_000, 'spouse', birth_year=1962)
    years, _ = life(mode, 3, [paid(110_000, 40_000, birth_year=1964), second])
    assert claims(years) == [30_000, 10_000, 20_000]


@MODES
def test_the_gain_from_waiting_counts_the_last_year(mode):
    """10,000 at the top of 110,000 in each of two years. All of it in the first year would reach lower."""
    years, _ = life(mode, 2, [paid(110_000, 20_000)])
    gain = 2 * tax(100_000, 10_000) - tax(90_000, 20_000)
    assert years[-1].deduction_advantage_vs_now == pytest.approx(gain, abs=0.01)


# --- the last return ---


def last_return(income, years):
    """The tax on this income at death, with the brackets of the projection's last year."""
    brackets = default_tax_provider().get_combined_brackets(2025 + len(years), 'quebec')
    return tax_on_income(income, brackets)


def elections(rolled, first=True):
    return {'spousal_rollover': rolled > 0, 'tfsa_successor_holder': True, 'non_reg_primary_share': 0.5,
            'primary_dies_first': first, 'registered_rolled_fraction': rolled, 'non_reg_rolled_fraction': rolled}


@MODES
@pytest.mark.parametrize('rolled, first, used', [(0.0, True, 50_000), (1.0, True, 0), (1.0, False, 50_000)],
                         ids=['rollover declined', 'dies first with a rollover', 'dies second'])
def test_what_waits_comes_off_the_return_of_its_owner(mode, rolled, first, used):
    """Two adults, 120,000 and 80,000 in RRSPs, and 50,000 of the first adult's still waiting. A full rollover leaves
    nothing on the return of whoever dies first."""
    years, config = life(mode, 2, [
        retired('primary', 30_000, rrsp_balance=120_000, rrsp_undeducted_contributions=50_000),
        retired('spouse', 30_000, rrsp_balance=80_000)], estate_data=elections(rolled, first))
    estate = compute_after_tax_estate(years, objective_cfg(config))
    due = last_return(200_000 - used, years) if rolled else last_return(70_000, years) + last_return(80_000, years)
    assert estate.registered_tax == pytest.approx(due, abs=0.01)
    assert (estate.rrsp_deducted, estate.rrsp_deduction_lost) == pytest.approx((used, 50_000 - used))


@MODES
def test_someone_who_dies_at_work_deducts_what_they_delayed(mode):
    """The projection ends before the pay does, so 20,000 still waits. Every score that prices the RRSP sees it."""
    years, config = life(mode, 1, [paid(110_000, 30_000, birth_year=1980, rrsp_balance=90_000)],
                         estate_data=elections(0.0))
    cfg = objective_cfg(config)
    assert claims(years) == [10_000]
    assert compute_after_tax_estate(years, cfg).registered_tax == pytest.approx(last_return(70_000, years), abs=0.01)
    assert compute_net_benefit(years, cfg) == pytest.approx(years[-1].total_assets - last_return(70_000, years), abs=0.01)


@MODES
@pytest.mark.parametrize('waiting', [45_000, 80_000])
def test_every_dollar_is_deducted_once_or_lost(mode, waiting):
    """30,000 of pay in the last year, then a retirement that sells nothing. 10,000 in an RRSP and a taxable gain of
    20,000 are left for the last return."""
    member = paid(30_000, waiting, birth_year=1962, rrsp_balance=10_000, pension_income_annual=40_000)
    pot = {'accounts': {'non_reg': {'balance': 60_000, 'cost_basis': 20_000}}}
    years, config = life(mode, 3, [member], portfolio_data=pot,
                         estate_data={**elections(0.0), 'non_reg_primary_share': 1.0})
    estate = compute_after_tax_estate(years, objective_cfg(config))
    left = waiting - 30_000
    assert claims(years) == [30_000, 0, 0]
    assert (estate.rrsp_deducted, estate.rrsp_deduction_lost) == pytest.approx((min(left, 30_000), max(0, left - 30_000)))
    assert estate.total_tax == pytest.approx(last_return(30_000 - min(left, 30_000), years), abs=0.01)


@MODES
def test_a_date_that_the_household_chose_doesnt_outlive_it(mode):
    """The household put its claim off to 2030, and the projection ends in 2026."""
    member = retired('primary', 30_000, rrsp_balance=90_000, rrsp_undeducted_contributions=40_000,
                     rrsp_undeducted_first_deduction_year=2030)
    years, config = life(mode, 1, [member], estate_data=elections(0.0))
    assert compute_after_tax_estate(years, objective_cfg(config)).registered_tax == pytest.approx(last_return(50_000, years), abs=0.01)


@MODES
def test_the_report_names_what_was_delayed_until_death(mode):
    """20,000 delayed on purpose, by someone who dies first and leaves everything to the other. It is lost, and the
    report said nothing."""
    years, config = life(mode, 1, [paid(110_000, 30_000, birth_year=1980, rrsp_balance=90_000),
                                   working('spouse', 50_000)], estate_data=elections(1.0))
    assert compute_after_tax_estate(years, objective_cfg(config)).rrsp_deduction_lost == pytest.approx(20_000)
    summary = worst_rrsp_deduction_carry_forward([summarize_rrsp_deduction_carry_forward(years)])
    cfg = {'assumptions': {'rrsp_deduction_carried_forward': summary}}
    warning, = (a for a in active_approximations(cfg) if a.id == 'rrsp_deduction_carried_forward')
    said, = warning.findings(FidelityContext(cfg=cfg))
    assert said.startswith('$20,000 was still undeducted at the end of the horizon.')


def test_a_single_adult_deducts_it_whatever_the_document_says_of_a_rollover():
    """The tutorial's documents ask for a rollover to a spouse who doesn't exist. The RRSP was taxed on that spouse's
    return, and the 40,000 waited on another one."""
    doc = {**copy.deepcopy(DOCUMENTS[0].values[0]), 'liabilities': [], 'properties': []}
    doc['accounts'].append({'id': 'mine', 'kind': 'rrsp', 'owner': 'p1', 'balance': {'amount': 90_000, 'as_of': '2026-07-12'}, 'acb': None,
                            'beneficiary': None, 'successor_holder': None, 'holdings': []})
    doc['people'][0]['room']['rrsp'] = {'contribution_room': 0, 'as_of': '2026-07-12',
                                        'undeducted_contributions': 40_000}
    assert doc['estate']['default_spousal_rollover'] and len(doc['people']) == 1
    cfg = to_internal_config(doc)
    cfg['assumptions']['horizon_age'] = 46  # one year
    config = SimulationConfig.from_dict(cfg)
    years = FamilySimulation(config).run()
    estate = compute_after_tax_estate(years, objective_cfg(config))
    assert len(years) == 1 and years[0].primary_rrsp > 90_000
    assert (estate.rrsp_deducted, estate.rrsp_deduction_lost) == (40_000, 0)
    assert estate.registered_tax == pytest.approx(last_return(years[-1].primary_rrsp - 40_000, years), abs=0.01)


def test_the_schedule_report_drops_the_threshold_with_the_delay():
    """30,000 contributed in 2026, with 110,000 of pay in 2026 and in 2027, the last year. The report still stopped at
    the threshold in 2027, and called 10,000 lost."""
    lump = {'id': 'lump', 'role': 'primary', 'plan': 'rrsp', 'year': 2026,
            'amount': 30_000, 'source': 'external', 'deduct_from_year': 2026}
    years, config = life('yearly', 3, [paid(110_000, 0, rrsp_room_accumulated=30_000)], registered_contributions=[lump])
    report = summarize_deduction_schedule(config, years, True)['primary']
    made = [10_000, 20_000]
    assert claims(years) == [*made, 0]
    for schedule in (report['best'], report['as_declared']):
        assert [claim['amount'] for claim in schedule['claims']] == pytest.approx(made)
        assert schedule['tax_saved'] == pytest.approx(sum(year.rrsp_tax_savings for year in years))
    assert '    floor: never deduct below $100,000 (deduct_later_bracket_target) before the last year of pay' in (
        render_deduction_schedule({'primary': report}))


def test_the_schedule_report_never_delays_the_second_adult():
    """Only the first adult delays. The second adult's 30,000 comes off their 110,000 of pay in 2026, and the report
    stopped it at the first adult's threshold. The best schedule keeps 1,320 for 2027, because the bracket that starts
    at 108,680 holds 1,320 of each year's pay."""
    lump = {'id': 'lump', 'role': 'spouse', 'plan': 'rrsp', 'year': 2026,
            'amount': 30_000, 'source': 'external', 'deduct_from_year': 2026}
    couple = [paid(110_000, 0), paid(110_000, 0, 'spouse', rrsp_room_accumulated=30_000)]
    years, config = life('yearly', 3, couple, registered_contributions=[lump])
    report = summarize_deduction_schedule(config, years, True)
    assert claims(years) == [30_000, 0, 0]
    best, declared = report['spouse']['best'], report['spouse']['as_declared']
    assert [claim['amount'] for claim in declared['claims']] == pytest.approx([30_000])
    assert declared['tax_saved'] == pytest.approx(years[0].rrsp_tax_savings)
    assert [claim['amount'] for claim in best['claims']] == pytest.approx([28_680, 1_320])
    assert best['tax_saved'] == pytest.approx(tax(81_320, 28_680) + tax(108_680, 1_320))
    assert report['spouse']['floor'] == 'lowest_taxed_income'


def test_the_warning_covers_every_plan():
    """One plan carried 30,000 for a while and used it. In another, 20,000 waited until death."""
    used = {'engaged': True, 'first_carried_year': 3, 'first_carried_amount': 30_000.0, 'max_carried_forward': 30_000.0,
            'carried_at_horizon_end': 0.0}
    delayed = {'engaged': True, 'first_carried_year': None, 'first_carried_amount': 0.0, 'max_carried_forward': 0.0,
               'carried_at_horizon_end': 20_000.0}
    assert worst_rrsp_deduction_carry_forward([used, delayed]) == {**used, 'carried_at_horizon_end': 20_000.0}


def test_quebecs_waiting_interest_isnt_spent_on_a_return_without_income():
    """Each return has a taxable gain of 20,000, and 20,000 of interest that Quebec limited is left. The first adult's
    50,000 leaves nothing to deduct it from, so the second adult's return uses it."""
    plan = EstatePlan(**elections(0.0))
    _, quebec = default_tax_provider().get_split_brackets(2026, province='quebec')
    estate = compute_estate(
        members=couple_terminal_returns(registered_primary=0.0, registered_spouse=0.0, plan=plan,
                                        undeducted={'primary': 50_000.0, 'spouse': 0.0}),
        plan=plan, brackets=default_tax_provider().get_combined_brackets(2026, 'quebec'), tfsa=0.0, house_equity=0.0,
        debts=0.0, non_reg_fmv=80_000.0, non_reg_acb=0.0, qc_carry_forward=20_000.0, qc_provincial_brackets=quebec)
    assert estate.qc_carryforward_relief == pytest.approx(tax_on_income(20_000, quebec), abs=0.01)
    assert estate.qc_carryforward_relief > 0
