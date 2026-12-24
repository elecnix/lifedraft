"""Issue #711: the FHSA and Home Buyers' Plan money pays for the first home it is
withdrawn for, before the yearly cash check borrows or sells anything."""
import pytest

from rules_first_home import first_home_note
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_625_verdict_without_budget import _cottage, reports  # noqa: F401

TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _buy(time_step, *, price=90_000, closing_costs=0, living_costs=46_736,
         fhsa=40_000, rrsp=60_000, savings=0, credit=0):
    """The purchase year of an adult whose pay just covers their living costs, and
    who buys a first home without a mortgage. Nothing earns or costs interest."""
    config = SimulationConfig(
        projection_years=2, start_year=2026, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=0, mortgage_balance=0, mortgage_rate=0.0, amortization_years=25,
        margin_available=0, children=[], living_costs=living_costs, province='quebec',
        time_step=time_step, credit_facility_limit=credit, credit_facility_rate=0.0,
        portfolio_data={'accounts': {'non_reg': {
            'balance': savings, 'cost_basis': savings}}},
        family_members=[{'role': 'primary', 'id': 'buyer', 'gross_income': 60_000,
                         'birth_year': 1990, 'retirement_age': 65,
                         'cpp_monthly_estimated': 0, 'rrsp_balance': rrsp,
                         'fhsa_balance': fhsa, 'fhsa_room_accumulated': 0}],
        properties=[{'id': 'home', 'kind': 'principal_residence', 'net_equity': price,
                     'value_share': price, 'secured_share': 0.0,
                     'purchase': {'year': 2027, 'closing_costs': closing_costs}}],
        first_home_purchases=[{'buyer': 'buyer', 'year': 2027}])
    return FamilySimulation(config).run()[1]


# The pay is under 1 above the living costs.
def _about(amount):
    return pytest.approx(amount, abs=1)


def _sold(result):
    return {e['source']: e['gross_drawn'] for e in result.forced_liquidation_events}


@TIME_STEPS
def test_the_two_accounts_pay_the_price_without_tax(time_step):
    year = _buy(time_step)
    assert not year.ruined
    assert _sold(year) == {}
    assert year.forced_liquidation_tax == 0
    assert year.solvency_shortfall == 0
    assert year.total_rrsp == 0
    assert year.non_reg_balance == _about(10_000)
    assert year.total_assets == _about(100_000)


@TIME_STEPS
def test_only_the_rest_of_the_price_is_borrowed(time_step):
    """The savings stay whole: the line pays the 20,000 that the accounts don't cover."""
    year = _buy(time_step, price=120_000, savings=5_000, credit=50_000)
    assert _sold(year) == {'revolving_credit': _about(20_000)}
    assert year.non_reg_balance == _about(5_000)
    assert not year.ruined


@TIME_STEPS
def test_only_the_rest_of_the_price_is_sold(time_step):
    year = _buy(time_step, price=120_000, savings=25_000)
    assert _sold(year) == {'non_reg': _about(20_000)}
    assert year.forced_liquidation_tax == 0
    assert year.non_reg_balance == _about(5_000)


@TIME_STEPS
def test_an_rrsp_above_the_plans_limit_is_taxed_only_past_it(time_step):
    """The plan takes 60,000 of the 100,000. The FHSA is never cashed with tax."""
    year = _buy(time_step, price=110_000, rrsp=100_000)
    assert set(_sold(year)) == {'registered'}
    assert year.solvency_shortfall == _about(10_000)
    assert not year.ruined


@TIME_STEPS
def test_the_closing_costs_are_paid_too(time_step):
    year = _buy(time_step, closing_costs=4_000)
    assert _sold(year) == {}
    assert year.non_reg_balance == _about(6_000)


@TIME_STEPS
def test_the_home_money_does_not_pay_the_living_costs(time_step):
    """Living costs are 5,000 above the pay in both years. The line pays that, as it
    does in any year, and the 10,000 that the home didn't need stays in cash."""
    year = _buy(time_step, living_costs=51_736, credit=50_000)
    assert _sold(year) == {'revolving_credit': _about(5_000)}
    assert year.solvency_shortfall == _about(5_000)
    assert year.non_reg_balance == _about(10_000)


def test_the_result_says_which_account_paid():
    year = _buy('yearly', rrsp=100_000)
    assert year.first_home_withdrawal == {'fhsa': 40_000, 'rrsp': 60_000}
    assert first_home_note([year], 2026) == (
        "In 2027, $40,000 from the FHSA and $60,000 from the RRSP (Home Buyers' Plan) "
        "were withdrawn without tax for a first home.")


def test_every_report_says_where_the_money_came_from(reports):  # noqa: F811
    def buy(doc):
        doc['properties'].append(_cottage())
        doc['first_home_purchases'] = [
            {'buyer': 'p1', 'year': int(_cottage()['purchase']['date'][:4])}]
    rows, console, rendered = reports(change=buy)
    note = rows[0]['solvency']['first_home']
    assert "were withdrawn without tax for a first home." in note
    assert console.count(note) == 1
    from output_plugins import _html_code
    for name, text in rendered.items():
        assert (_html_code(note) if name == 'HtmlReport' else note) in text, name


def test_a_household_that_buys_no_first_home_gets_no_sentence(reports):  # noqa: F811
    rows, console, rendered = reports()
    assert all(row['solvency']['first_home'] is None for row in rows)
    for name, text in {'console': console, **rendered}.items():
        assert "for a first home" not in text, name
