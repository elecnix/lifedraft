"""Issue #820: nobody contributes to an RRSP after the year its owner turns 71.

The limit is the plan owner's age, so a spousal RRSP follows the spouse who owns it,
not the one who pays (CRA guide T4040, "Age limit for contributing to an RRSP"). A
deduction already carried forward stays usable. Every test runs the engine.
"""

import pytest

from output_plugins import HtmlReport
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy, StrategyType
from test_issue_568_aip_rrsp_transfer import _config as unused_resp, _run as collapse
from test_issue_576_resp_study_reinvestment import _config as study_resp
from trajectory_invariants import RUN_PATH_INVARIANTS, run_invariant

START = 2026
SALARY = 120_000


def _member(role, age_reached, *, room=200_000, salary=SALARY, **extra):
    return {'role': role, 'gross_income': salary, 'birth_year': START - age_reached,
            'retirement_age': 80, 'cpp_monthly_estimated': 0,
            'pension_income_annual': 0, 'rrsp_balance': 0,
            'rrsp_room_accumulated': room, **extra}


def _strategy(**shares):
    base = dict(rrsp_pct=0.0, spousal_rrsp_pct=0.0, tfsa_pct=0.0, resp_pct=0.0,
                non_reg_pct=0.0, fhsa_pct=0.0)
    return AllocationStrategy(name='test', strategy_type=StrategyType.CUSTOM,
                              **{**base, **shares})


def _run(*members, years=3, strategy=None, lump_sum=0, **overrides):
    """No return, no raise and no inflation: only contributions move the accounts."""
    options = dict(savings_rate=0.2, time_step='yearly')
    options.update(overrides)
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0,
        house_value=0, mortgage_balance=0, margin_available=0, children=[],
        family_members=list(members),
        retirement_data={'spending_target': 0, 'oas_annual_max': 0}, **options)
    return FamilySimulation(cfg, strategy or _strategy(rrsp_pct=1.0),
                            lump_sum=lump_sum).run()


def _contributed(results, account):
    return [r.contributions[account] for r in results]


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_the_year_of_71_is_the_last_one(time_step):
    """24,000 is saved a year. At 71 it goes to the RRSP; at 72 and 73 it can't."""
    results = _run(_member('primary', 71), time_step=time_step)
    assert _contributed(results, 'primary_rrsp') == pytest.approx([24_000, 0, 0])
    assert _contributed(results, 'non_reg') == pytest.approx([0, 24_000, 24_000])


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_the_spouses_own_plan_follows_their_age(time_step):
    results = _run(_member('primary', 50, room=0), _member('spouse', 71),
                   strategy=_strategy(non_reg_pct=1.0), time_step=time_step)
    paid = _contributed(results, 'spouse_rrsp')
    assert paid[0] > 1_000
    assert paid[1:] == [0, 0]
    assert [sum(r.contributions.values()) for r in results] == pytest.approx([48_000] * 3)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
@pytest.mark.parametrize("payer_age, owner_age, spousal_open, own_open", [
    (75, 60, True, False),   # an older worker can still pay into a younger spouse's plan
    (60, 75, False, True),   # a younger worker can't pay into an older spouse's
    (75, 75, False, False),
])
def test_a_spousal_plan_follows_the_age_of_its_owner(
        payer_age, owner_age, spousal_open, own_open, time_step):
    first = _run(_member('primary', payer_age),
                 _member('spouse', owner_age, room=0, salary=20_000),
                 strategy=_strategy(rrsp_pct=0.5, spousal_rrsp_pct=0.5,
                                    spousal_splitting=True),
                 years=1, time_step=time_step)[0].contributions
    assert (first['spousal_rrsp'] > 1_000) is spousal_open
    assert (first['primary_rrsp'] > 1_000) is own_open
    if not spousal_open:
        assert first['spousal_rrsp'] == 0
    if not own_open:
        assert first['primary_rrsp'] == 0
    assert sum(first.values()) == pytest.approx(28_000)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
@pytest.mark.parametrize("payer_age, owner_age, expected", [
    (75, 60, {'spousal_rrsp': 50_000}),
    (60, 75, {'primary_rrsp': 50_000}),
    (75, 75, {'non_reg': 50_000}),
])
def test_a_lump_sum_fills_only_a_plan_that_is_open(
        payer_age, owner_age, expected, time_step):
    first = _run(_member('primary', payer_age, room=50_000),
                 _member('spouse', owner_age, room=0, salary=20_000),
                 strategy=_strategy(rrsp_pct=0.5, spousal_rrsp_pct=0.5,
                                    spousal_splitting=True),
                 savings_rate=0.0, years=1, lump_sum=50_000, time_step=time_step,
                 )[0].contributions
    assert {k: v for k, v in first.items() if v} == pytest.approx(expected)


def test_an_older_payers_room_still_grows_for_a_younger_spouses_plan():
    """18% of 120,000 is 21,600 of new room a year, all of it for the spousal plan."""
    results = _run(_member('primary', 72, room=0),
                   _member('spouse', 60, room=0, salary=20_000),
                   strategy=_strategy(spousal_rrsp_pct=1.0, spousal_splitting=True),
                   savings_rate=0.5)
    assert _contributed(results, 'primary_rrsp') == [0, 0, 0]
    assert _contributed(results, 'spousal_rrsp') == pytest.approx([0, 21_600, 21_600])


def test_a_deduction_carried_forward_is_still_claimed_after_71():
    """60,000 contributed earlier and never deducted, at a salary of 120,000."""
    results = _run(_member('primary', 73, rrsp_undeducted_contributions=60_000),
                   savings_rate=0.0)
    assert _contributed(results, 'primary_rrsp') == [0, 0, 0]
    assert results[0].rrsp_tax_savings > 10_000


def test_the_yearly_cash_check_still_counts_the_money():
    """The savings that leave the RRSP for the non-registered account can pay bills."""
    results = _run(_member('primary', 72), years=1, living_costs=90_000)
    first = results[0]
    assert first.contributions['non_reg'] == pytest.approx(24_000)
    assert first.solvency_engaged
    assert first.contributions_total == pytest.approx(24_000)


@pytest.mark.parametrize("role, age, plan_role, refused", [
    ('primary', 71, 'primary', False), ('primary', 72, 'primary', True),
    ('spouse', 71, 'spousal', False), ('spouse', 72, 'spousal', True),
    ('spouse', 71, 'spouse', False), ('spouse', 72, 'spouse', True)])
def test_a_declared_contribution_the_law_forbids_is_refused(role, age, plan_role, refused):
    other = {'primary': 'spouse', 'spouse': 'primary'}[role]
    members = sorted([_member(role, age), _member(other, 50)],
                     key=lambda m: m['role'] != 'primary')
    declared = [{'id': 'gift_to_self', 'plan': 'rrsp', 'role': plan_role,
                 'amount': 10_000, 'year': START, 'source': 'external',
                 'deduct_from_year': START}]
    if refused:
        with pytest.raises(ValueError, match="turns 71"):
            _run(*members, years=1, savings_rate=0.0, registered_contributions=declared)
    else:
        booked = _run(*members, years=1, savings_rate=0.0,
                      registered_contributions=declared)[0]
        assert booked.contributions[f'{plan_role}_rrsp'] == pytest.approx(10_000)


@pytest.mark.parametrize("primary_age, spouse_age, to_primary, to_spouse", [
    (71, 60, 40_000, 0), (72, 60, 0, 40_000), (72, 72, 0, 0)])
def test_unused_resp_earnings_move_only_to_an_open_rrsp(
        primary_age, spouse_age, to_primary, to_spouse):
    """The earnings that no open RRSP can take are taxed instead."""
    cfg = unused_resp(
        primary_room=40_000, spouse_room=40_000,
        primary_overrides={'birth_year': START - primary_age, 'retirement_age': 80},
        spouse_overrides={'birth_year': START - spouse_age, 'retirement_age': 80})
    first = collapse(cfg)[0]
    assert first.primary_rrsp == pytest.approx(to_primary)
    assert first.spouse_rrsp == pytest.approx(to_spouse)
    assert (first.resp_aip_tax > 1_000) is (to_primary + to_spouse == 0)


@pytest.mark.parametrize("age, open_plan", [(71, True), (72, False)])
def test_study_money_goes_to_an_rrsp_only_while_it_is_open(age, open_plan):
    """More RRSP room than TFSA room, so an open RRSP comes first."""
    cfg = study_resp(tfsa_room=1_000, rrsp_room=100_000)
    cfg['family']['members'][0].update(birth_year=START - age, retirement_age=80)
    config = SimulationConfig.from_dict(cfg)
    first = FamilySimulation(config, _strategy(tfsa_pct=1.0)).run()[0]
    paid_out = first.resp_eap_paid + first.resp_pse_paid
    assert paid_out > 5_000
    assert (first.primary_rrsp > 0) is open_plan
    assert first.total_tfsa + first.primary_rrsp + first.non_reg_balance >= paid_out - 0.01


@pytest.mark.parametrize("account, owner_born", [
    ('primary_rrsp', 'primary_birth_year'), ('spousal_rrsp', 'spouse_birth_year'),
    ('spouse_rrsp', 'spouse_birth_year')])
def test_the_yearly_check_catches_a_late_contribution(account, owner_born):
    """The owner turns 71 in the first year, so only the second one is refused."""
    results = _run(_member('primary', 50), _member('spouse', 50), years=2)
    for r in results:
        r.contributions[account] = 100.0
    ctx = {'start_year': START, 'primary_birth_year': START - 50,
           'spouse_birth_year': START - 50, owner_born: START - 71}
    found = run_invariant('no_rrsp_contribution_after_71', results, ctx)
    assert [v.year for v in found] == [START + 1]


def test_every_projection_runs_that_check():
    assert 'no_rrsp_contribution_after_71' in RUN_PATH_INVARIANTS


@pytest.mark.parametrize("primary_age, spouse_age, account", [
    (71, 71, 'primary_rrsp'), (72, 71, 'spouse_rrsp'), (72, 72, 'primary_tfsa')])
def test_the_printed_plan_invests_only_in_an_open_rrsp(
        monkeypatch, primary_age, spouse_age, account):
    """50,000 of cash, with 50,000 of room in each plan: all of it goes to the first
    one that is open."""
    members = [_member('primary', primary_age, room=50_000, tfsa_room_accumulated=50_000),
               _member('spouse', spouse_age, room=50_000, tfsa_room_accumulated=50_000)]
    cfg = {'family': {'members': members}, 'property': {'margin_available': 0},
           'assumptions': {'start_year': START}}
    monkeypatch.setattr(HtmlReport, '_render_plan_template',
                        lambda self, **shown: shown['initial_alloc'])
    monkeypatch.setattr(HtmlReport, '_compute_yearly_cashflow', lambda *a, **k: [])
    alloc = HtmlReport([], cfg)._render_execution_plan(
        {'cash_out': 50_000, 'readvanceable_mortgage': False, 'deduct_later': False})
    assert {k: v for k, v in vars(alloc).items() if v} == pytest.approx({account: 50_000})
