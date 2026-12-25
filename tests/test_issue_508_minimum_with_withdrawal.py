"""The minimum that the law takes out of a RRIF or a LIF comes first, and the planned withdrawal
is made on top of it (#508). Each used to be taxed without the other, so the plan came up short and
an emergency sale paid for the rest."""
import pytest

from decumulation import summarize_drawdown_shortfall
from liquidation_waterfall import summarize_solvency
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_691_emergency_sale_tax import BRACKETS, MODES, OAS, OAS_THRESHOLD, first_year, retired, tax
from test_issue_787_property_sale_price import home_sale, seen, tax_and_oas  # noqa: F401 -- seen is a fixture
from trajectory_invariants import run_invariant


def aged_76(role, pension, rrsp):
    """At 76, a RRIF of 400,000 owes 23,920, which is 5.98%."""
    return retired(role, pension, rrsp_balance=rrsp, birth_year=1950)


# --- one year, by hand ---


@MODES
@pytest.mark.parametrize('sellers', [('primary',), ('spouse',), ('primary', 'spouse')])
def test_the_minimum_the_withdrawal_and_a_home_sale_add_up_to_one_return(seen, mode, sellers):  # noqa: F811
    pensions = {'primary': 74_000, 'spouse': 60_000}
    rrsp = {role: 400_000 if role in sellers else 0 for role in pensions}
    sale = {**home_sale(300_000, 200_000), 'owner_roles': {role: 1 / len(sellers) for role in sellers}}
    year = first_year(mode, [aged_76(role, pensions[role], rrsp[role]) for role in pensions], order=['rrsp'],
                      spending=134_000 + 12_000 + 2 * OAS + 60_000, house_value=300_000, principal_sale=sale)
    left = {'primary': year.primary_rrsp, 'spouse': year.spouse_rrsp}
    by_hand = {role: tax_and_oas(pensions[role] + 6_000, rrsp[role] - left[role]
                                 + (50_000 / len(sellers) if role in sellers else 0)) for role in pensions}
    booked = year.principal_sale_disposition_tax + year.forced_withdrawal_tax + seen['planned_tax']
    assert seen['planned'] > 0 and not year.forced_liquidation_events
    assert booked == pytest.approx(sum(income_tax for income_tax, _ in by_hand.values()), abs=0.02)
    for role, (_, oas_back) in by_hand.items():
        assert seen['ws'].oas_taken_back_by_owner.get(role, 0) == pytest.approx(oas_back, abs=0.01), role
    assert 2 * OAS - year.oas_income == pytest.approx(sum(back for _, back in by_hand.values()), abs=0.01)


@MODES
def test_the_minimum_pays_for_the_oas_it_takes_back_before_it_is_reinvested(mode):
    """5,000 to find, and a minimum that brings more."""
    year = first_year(mode, [aged_76('primary', 74_000, 400_000)], spending=80_000 + OAS + 5_000)
    income_tax, oas_back = tax_and_oas(80_000, 23_920)
    assert oas_back == pytest.approx(2_625.75)
    assert year.forced_withdrawal_reinvested == pytest.approx(23_920 - income_tax - oas_back - 5_000, abs=0.01)
    assert year.total_rrsp == pytest.approx(400_000 - 23_920)


@MODES
def test_what_the_pensions_leave_pays_for_that_oas_first(mode):
    """The pensions leave 10,000, so the whole minimum is reinvested after tax."""
    year = first_year(mode, [aged_76('primary', 74_000, 400_000)], spending=80_000 + OAS - 10_000)
    assert year.forced_withdrawal_reinvested == pytest.approx(23_920 - tax(80_000, 23_920), abs=0.01)
    assert year.drawdown_net_target == 0


@MODES
def test_a_lif_minimum_comes_first_too(mode):
    """The locked-in account becomes a LIF in the first year, and owes a minimum in the second."""
    member = retired('primary', 74_000, birth_year=1950, tfsa_balance=300_000)
    before, year = project(mode, [member], ['tfsa'], 80_000 + OAS + 60_000, years=2, growth=0.0, inflation=0.0, pot=(0, 0),
                           lira_data={'balance': 400_000, 'birth_year': 1950, 'jurisdiction': 'quebec',
                                      'reference_rate': 0.06})
    income_tax, oas_back = tax_and_oas(80_000, year.lif_withdrawal)
    assert oas_back > 1_000
    assert year.solvency_shortfall == pytest.approx(0, abs=0.01)
    assert before.total_tfsa - year.total_tfsa == pytest.approx(
        60_000 - (year.lif_withdrawal - income_tax - oas_back), abs=0.01)


# --- bracket filling ---


def room(income):
    """What is left of the bracket that ``income`` reaches."""
    return min(b['min'] for b in BRACKETS if b['min'] > income) - income


@MODES
@pytest.mark.parametrize('rrsp, minimum, left', [(100_000, 5_980, True), (400_000, 23_920, False)])
def test_a_minimum_uses_up_its_owners_bracket_only(mode, rrsp, minimum, left):
    """The first adult has a RRIF. The second, at 67, has an RRSP, and fills their own bracket."""
    members = [{**aged_76('primary', 30_000, rrsp), 'tfsa_balance': 200_000}, retired('spouse', 10_000, rrsp_balance=100_000)]
    year = first_year(mode, members, order=['rrsp_bracket_fill', 'tfsa'], spending=52_000 + 2 * OAS + 90_000)
    first, second = room(36_000 + OAS) - minimum, room(16_000 + OAS)
    assert (first > 0) is left
    assert year.primary_rrsp == pytest.approx(rrsp - minimum - max(0, first), abs=0.01)
    assert year.spouse_rrsp == pytest.approx(100_000 - second, abs=0.01)
    assert year.total_tfsa < 200_000


# --- a year that the savings can't pay for ---


@MODES
def test_a_year_that_what_is_left_pays_in_part(mode):
    """The whole RRSP goes, 1,196 of it by law. A TFSA that the plan leaves out then pays 12,000 of the gap.

    It stands for two older tests, on a year whose forced minimum came in short (#491, #537)."""
    member = {**aged_76('primary', 30_000, 20_000), 'tfsa_balance': 12_000}
    year = first_year(mode, [member], order=['rrsp'], spending=36_000 + OAS + 40_000)
    gap = 40_000 - (20_000 - tax(36_000, 20_000))
    assert 24_000 < gap < 26_000
    assert year.drawdown_shortfall == pytest.approx(gap, abs=0.01)
    assert year.solvency_covered == pytest.approx(12_000, abs=0.01)
    drawdown, solvency = summarize_drawdown_shortfall([year]), summarize_solvency([year])
    assert drawdown['exhausted'] and solvency['ruined']
    assert drawdown['first_shortfall_year'] == solvency['first_ruin_year'] == 1
    assert solvency['uncovered_shortfall'] == pytest.approx(gap - 12_000, abs=0.01)
    assert run_invariant('drawdown_shortfall_surfaced', [year], {}) == []


# --- 25 years ---


def project(mode, members, order, spending, *, years=25, growth=0.05, inflation=0.02, pot=(400_000, 240_000), **config):
    return FamilySimulation(SimulationConfig(
        projection_years=years, start_year=2026, investment_return=growth, inflation=inflation, salary_growth=0.0,
        mortgage_balance=0, mortgage_rate=0.05, amortization_years=25, margin_available=0, children=[], time_step=mode,
        family_members=members, savings_rate=0.0, house_value=0, non_reg_yield_rate=0.02 if growth else 0.0,
        portfolio_data={'accounts': {'non_reg': {'balance': pot[0], 'cost_basis': pot[1]}}}, cash_flows=[],
        retirement_data={'spending_target': spending, 'oas_annual_max': OAS, 'oas_clawback_threshold': OAS_THRESHOLD,
                         'drawdown_order': order}, **config)).run()


@MODES
def test_a_couple_that_withdraws_above_its_minimums_for_twenty_years(mode):
    """The golden household never does both in a year, so it can't see this."""
    def adult(role, birth_year, pension, **accounts):
        return {**retired(role, pension, birth_year=birth_year, **accounts), 'cpp_monthly_estimated': 800}
    years = project(mode, [adult('primary', 1956, 20_000, rrsp_balance=900_000, tfsa_balance=150_000),
                           adult('spouse', 1964, 0, rrsp_balance=300_000, tfsa_balance=60_000)],
                    ['rrsp', 'non_reg', 'tfsa'], 110_000)
    both = [year for year in years if year.forced_rrif_withdrawal > 0 and year.drawdown_net_delivered > 0.01]
    assert len(both) >= 20
    assert max(year.solvency_shortfall for year in years) == pytest.approx(0, abs=0.01)
    for name in ('drawdown_meets_net_target', 'drawdown_shortfall_surfaced'):
        assert run_invariant(name, years, {}) == []
    assert years[-1].total_assets == pytest.approx(2_322_822.14, abs=0.01)
