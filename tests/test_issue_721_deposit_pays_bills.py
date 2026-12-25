"""Issue #721: a deposit that can be cashed pays the bills that nothing else has paid.

One adult in Quebec with 40,000 of savings and a 0% return. Every amount is invented."""
import re

import pytest

import input_contract
import output_plugins
from countries.canada.adapter import CanadaAdapter
from deposit_term import first_cashable_year
from liquidation_waterfall import summarize_solvency
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_936_deposit_products import _load_example_doc

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
OPEN = [{'rate': 0.03}]
TERM = [{'rate': 0.05, 'duration_days': 730}, {'rate': 0.03}]
GAP = 3_263.49  # 60,000 of pay less its tax, for a budget of 50,000


def deposit(schedule, amount=40_000.0, **declared):
    return {'id': 'savings', 'label': 'Bank savings', 'account_kind': 'non_reg', 'fund_amount': amount,
            'funding_source': 'non_reg', 'rate_schedule': schedule, 'tax_character': 'interest', **declared}


def run(mode, product, *, years=1, savings=40_000.0, rrsp=0.0, retired=False, tfsa=0.0, **config):
    member = {'role': 'primary', 'id': 'primary', 'gross_income': 0 if retired else 60_000,
              'birth_year': 1956 if retired else 1980, 'retirement_age': 65,
              'cpp_monthly_estimated': 1_000 if retired else 0, 'rrsp_balance': rrsp,
              'tfsa_balance': tfsa, 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0}
    built = SimulationConfig(**{**dict(
        family_members=[member], projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0,
        salary_growth=0.0, non_reg_yield_rate=0.0, province='quebec', children=[], house_value=0.0,
        mortgage_balance=0.0, margin_available=0, savings_rate=0.0, time_step=mode,
        portfolio_data={'accounts': {'non_reg': {'balance': savings, 'cost_basis': savings}}},
        retirement_data={'spending_target': 50_000.0, 'drawdown_order': ['non_reg', 'tfsa', 'rrsp']} if retired else {},
        living_costs=None if retired else 50_000.0, deposit_product=product), **config})
    return FamilySimulation(built, adapter=CanadaAdapter(built)).run()


def drawn(year):
    return {event['source']: round(event['gross_drawn'], 2) for event in year.forced_liquidation_events}


@MODES
def test_a_deposit_without_a_term_pays_the_gap(mode):
    for year in run(mode, deposit(OPEN), years=3):
        assert year.solvency_shortfall == pytest.approx(GAP, abs=0.01)
        assert drawn(year) == {'deposit': GAP}
        assert not year.ruined and year.forced_liquidation_tax == 0


@MODES
def test_the_money_taken_out_earns_nothing_from_the_next_year(mode):
    alone = run(mode, deposit(OPEN), years=2, living_costs=0.0)
    first, second = run(mode, deposit(OPEN), years=2)
    growth = alone[0].deposit_product_balance / 40_000
    assert growth > 1.01
    assert first.deposit_product_balance == pytest.approx(40_000 * growth - GAP, abs=0.01)
    assert second.deposit_product_balance == pytest.approx(first.deposit_product_balance * growth - GAP, abs=0.01)
    assert second.total_assets == pytest.approx(second.deposit_product_balance)


@MODES
def test_a_running_term_keeps_the_deposit_closed(mode):
    """730 days from 1 January 2026 end on 1 January 2028."""
    years = run(mode, deposit(TERM), years=3)
    assert [drawn(year) for year in years] == [{}, {}, {'deposit': GAP}]
    assert [year.ruined for year in years] == [True, True, False]


@MODES
def test_the_document_can_open_a_running_term(mode):
    year = run(mode, deposit(TERM, cashable_during_term=True))[0]
    assert drawn(year) == {'deposit': GAP} and not year.ruined
    assert year.closed_deposit == {}


@MODES
def test_the_deposit_comes_after_the_reserve_and_before_the_credit_line(mode):
    """The reserve holds 1,000 and the deposit 1,500. The credit line pays the rest, and the RRSP stays."""
    year = run(mode, deposit([{'rate': 0.0}], amount=1_500.0), savings=2_500.0, rrsp=50_000.0,
               emergency_reserve_target_months=0.24, emergency_reserve_rate=0.0, emergency_reserve_held_in='non_reg',
               credit_facility_limit=10_000.0, credit_facility_rate=0.08)[0]
    assert list(drawn(year)) == ['emergency_reserve', 'deposit', 'revolving_credit']
    assert drawn(year)['deposit'] == 1_500
    assert sum(drawn(year).values()) == pytest.approx(GAP, abs=0.02)
    assert year.primary_rrsp == 50_000


@MODES
def test_a_closed_deposit_is_skipped_and_the_others_pay(mode):
    year = run(mode, deposit(TERM), rrsp=50_000.0, credit_facility_limit=1_000.0, credit_facility_rate=0.08)[0]
    assert set(drawn(year)) == {'revolving_credit', 'registered'}
    assert not year.ruined and year.primary_rrsp < 50_000
    assert year.deposit_product_balance > 40_000
    # It would have paid all of the gap.
    assert year.closed_deposit['would_have_paid'] == pytest.approx(GAP, abs=0.01)


@MODES
@pytest.mark.parametrize('months, amount, would_pay', [
    (0.24, 5_000.0, GAP - 1_000), (0.24, 1_500.0, 1_500), (0.24, 0.50, 0.50), (2.4, 5_000.0, 0)])
def test_a_closed_deposit_would_pay_only_what_the_reserve_leaves(mode, months, amount, would_pay):
    """The reserve holds 1,000, or 10,000, which pays the whole gap."""
    year = run(mode, deposit([{'rate': 0.0, 'duration_days': 730}], amount=amount), savings=20_000.0,
               emergency_reserve_target_months=months, emergency_reserve_rate=0.0,
               emergency_reserve_held_in='non_reg')[0]
    assert drawn(year)['emergency_reserve'] == pytest.approx(min(GAP, months / 12 * 50_000), abs=0.01)
    if would_pay:
        assert year.closed_deposit['would_have_paid'] == pytest.approx(would_pay, abs=0.01)
    else:
        assert year.closed_deposit == {}


@MODES
def test_a_retired_household_isnt_out_of_money_with_a_full_deposit(mode):
    """Planned withdrawals empty the RRSP (#853). The deposit then pays the sixth year."""
    years = run(mode, deposit(OPEN), years=6, rrsp=200_000.0, retired=True)
    assert [year.ruined for year in years] == [False] * 6
    assert drawn(years[5]) == {'deposit': pytest.approx(25_932, abs=1)}
    assert summarize_solvency(years)['uncovered_shortfall'] == 0


@pytest.mark.parametrize('schedule, declared, year', [
    (OPEN, {}, 2026),
    ([{'rate': 0.05, 'duration_days': 365}, {'rate': 0.01}], {}, 2027),
    ([{'rate': 0.05, 'duration_days': 366}, {'rate': 0.01}], {}, 2028),
    ([{'rate': 0.05, 'duration_days': 100}, {'rate': 0.01}], {}, 2027),
    (TERM, {}, 2028),
    ([{'rate': 0.05, 'duration_days': 1826}], {}, 2031),
    ([{'rate': 0.05, 'duration_days': 1826.5}], {}, 2032),
    ([{'rate': 0.05, 'duration_years': 5}, {'rate': 0.01}], {}, 2031),
    ([{'rate': 0.05, 'duration_years': 1.5}, {'rate': 0.01}], {}, 2028),
    ([{'rate': 0.05, 'duration_years': 1}, {'rate': 0.04, 'duration_days': 365}, {'rate': 0.01}], {}, 2028),
    # Parts of a year add up before they are rounded.
    ([{'rate': 0.05, 'duration_years': 0.5}, {'rate': 0.04, 'duration_years': 0.5}], {}, 2027),
    ([{'rate': 0.05, 'duration_years': 1 / 12}] * 12, {}, 2027),
    ([{'rate': 0.05, 'duration_years': 1.5}, {'rate': 0.04, 'duration_years': 1.5}], {}, 2029),
    ([{'rate': 0.05, 'duration_days': 182.5}, {'rate': 0.04, 'duration_days': 182.5}], {}, 2027),
    ([{'rate': 0.05, 'duration_years': 0.5}, {'rate': 0.04, 'duration_days': 183}], {}, 2028),
    ([{'rate': 0.05, 'duration_years': 1.1}, {'rate': 0.04, 'duration_years': 0.9}], {}, 2028),
    (OPEN, {'cashable_during_term': True}, 2026),
    # 789 days end on 29 February 2028.
    ([{'rate': 0.05, 'duration_days': 789}, {'rate': 0.04, 'duration_years': 0.5}, {'rate': 0.04, 'duration_days': 125}],
     {}, 2030),
    ([{'rate': 0.05, 'duration_days': 789}, {'rate': 0.04, 'duration_years': 1}, {'rate': 0.04, 'duration_days': 307}],
     {}, 2030),
    ([{'rate': 0.05, 'duration_days': 789}, {'rate': 0.04, 'duration_years': 1}], {}, 2030),
    (TERM, {'cashable_during_term': False}, 2028),
    (TERM, {'cashable_during_term': True}, 2026),
])
def test_the_first_year_in_which_a_deposit_can_be_cashed(schedule, declared, year):
    assert first_cashable_year(deposit(schedule, **declared), 2026) == year


REFUSAL = ("deposit product 'savings' says that it can't be cashed during its term, but no step of its "
           "rate_schedule has a duration. Give the term a duration, or remove cashable_during_term (issue #721).")


def document(product):
    doc = _load_example_doc()
    doc['decisions']['deposit_products'] = [product]
    return doc


def test_a_deposit_closed_without_a_term_is_refused():
    with pytest.raises(ValueError, match=re.escape(REFUSAL)):
        input_contract.to_internal_config(document(deposit(OPEN, cashable_during_term=False)))


@pytest.mark.parametrize('declared', [{}, {'cashable_during_term': False}, {'cashable_during_term': True}])
def test_a_step_that_can_never_start_is_refused(declared):
    product = deposit([{'rate': 0.03}, {'rate': 0.05, 'duration_days': 730}], **declared)
    with pytest.raises(ValueError, match=re.escape(
            "deposit product 'savings': step 1 of its rate_schedule has no duration, so it never ends and the "
            "steps after it never start. Give it a duration, or make it the last step (issue #721).")):
        input_contract.to_internal_config(document(product))


def test_a_term_in_years_can_be_declared_closed():
    product = deposit([{'rate': 0.05, 'duration_years': 5}], cashable_during_term=False)
    assert input_contract.to_internal_config(document(product))['deposit_products'] == [product]


@pytest.mark.parametrize('duration, said', [
    ({'duration_years': 101}, '101 years'), ({'duration_days': 36_526}, '36526 days')])
def test_a_step_longer_than_a_century_is_refused(duration, said):
    product = deposit([{'rate': 0.05, 'duration_years': 1}, {'rate': 0.05, **duration}])
    with pytest.raises(ValueError, match=re.escape(
            f"deposit product 'savings': step 2 of its rate_schedule lasts {said}, and a step can't last more than "
            f"100 years (36,525 days). Check its duration, or leave it out if the last step has no end (issue #721).")):
        input_contract.to_internal_config(document(product))


@pytest.mark.parametrize('duration', [{'duration_years': 100}, {'duration_days': 36_525}])
def test_a_step_of_a_century_is_accepted(duration):
    product = deposit([{'rate': 0.05, **duration}])
    assert input_contract.to_internal_config(document(product))['deposit_products'] == [product]


@pytest.mark.parametrize('cashable', [True, False])
def test_the_document_says_whether_a_term_can_be_broken(cashable):
    product = deposit(TERM, cashable_during_term=cashable)
    mapped = input_contract.to_internal_config(document(product))
    assert mapped['deposit_products'] == [product]
    config = SimulationConfig.from_dict({**mapped, 'deposit_product': product})
    assert config.to_dict()['deposit_product'] == product


# ---- the report ----

def report(capsys, years):
    output_plugins._print_solvency_report([{'label': 'As declared', 'solvency': summarize_solvency(years)}])
    return capsys.readouterr().out


def test_the_report_says_when_a_closed_deposit_would_have_helped(capsys):
    printed = report(capsys, run('yearly', deposit(TERM), years=3))
    assert ("As declared: the deposit 'Bank savings' would have paid $3,263 of what was missing in year 1, "
            "but its term keeps it closed until 2028.\n"
            '    It was also closed when money was missing in year 2.\n'
            '    If the bank lets you cash it earlier, declare cashable_during_term: true.\n') in printed
    assert 'UNCOVERED SHORTFALL: $6,527' in printed


def test_the_report_says_it_when_other_accounts_paid(capsys):
    printed = report(capsys, run('yearly', deposit(TERM), rrsp=50_000.0))
    assert 'would have paid $3,263 of what was missing in year 1,' in printed
    assert 'UNCOVERED' not in printed and 'also closed' not in printed


def test_the_report_doesnt_suggest_what_the_document_already_says(capsys):
    printed = report(capsys, run('yearly', deposit(TERM, cashable_during_term=False)))
    assert 'keeps it closed until 2028' in printed and 'declare cashable_during_term' not in printed


@pytest.mark.parametrize('product, living_costs', [(None, 50_000.0), (deposit(OPEN), 50_000.0), (deposit(TERM), 0.0)])
def test_the_report_says_nothing_when_no_closed_deposit_was_needed(capsys, product, living_costs):
    printed = report(capsys, run('yearly', product, living_costs=living_costs))
    assert 'would have paid' not in printed and 'cashable_during_term' not in printed


def test_the_report_names_the_deposit_that_paid(capsys):
    assert re.search(r'Deposit \(untaxed\) +\$ +3,263 \(gross drawn\)', report(capsys, run('yearly', deposit(OPEN))))
