"""Issue #601: the forced LIF minimum must reach the household.

The minimum left the LIF and arrived nowhere: it paid for no spending, no tax
was charged on it, and nothing was reinvested. Every test runs the engine.
"""

import json
from pathlib import Path

import pytest

import input_contract
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from tax_calculator import tax_on_income
from tax_data import TaxDataProvider

START = 2041
EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')


def _run(lif=500_000.0, *, spending=1_000.0, pension=40_000.0, tfsa=0.0,
         non_reg=0.0, years=7, retirement_age=65, salary=0.0,
         birth_year=1970, spouse_birth_year=1972, conversion_year=None,
         strategy=None, fhsa_room=None, **overrides):
    lira = {'balance': lif, 'birth_year': birth_year,
            'jurisdiction': 'quebec', 'reference_rate': 0.06}
    if conversion_year is not None:
        lira['conversion_year'] = conversion_year
    fhsa = {} if fhsa_room is None else {'fhsa_room_accumulated': fhsa_room}
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        # No taxable distribution either, so only the forced cash moves a balance.
        non_reg_yield_rate=0.0,
        inflation=0.0, salary_growth=0.0, house_value=0, mortgage_balance=0,
        margin_available=0, children=[], lira_data=lira,
        family_members=[
            {'role': 'primary', 'gross_income': salary, 'birth_year': birth_year,
             'retirement_age': retirement_age, 'tfsa_balance': tfsa,
             'cpp_monthly_estimated': 0, 'pension_income_annual': pension, **fhsa},
            {'role': 'spouse', 'gross_income': 0, 'birth_year': spouse_birth_year,
             'retirement_age': 65, 'cpp_monthly_estimated': 0,
             'pension_income_annual': 0, **fhsa}],
        portfolio_data={'non_registered_balance': non_reg},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0},
        **overrides)
    return FamilySimulation(cfg, strategy=strategy).run()


def _brackets(year):
    provider = TaxDataProvider()
    provider.indexation_rate = 0.0
    return provider.get_combined_brackets(year, 'quebec')


def _tax_on_top(income, extra, year):
    brackets = _brackets(year)
    return tax_on_income(income + extra, brackets) - tax_on_income(income, brackets)


def _tax_on_top_of_90_000(lif, year):
    """A worker's LIF is taxed with the whole return (#325). Up to 107,818 of income, that is
    20.5% x 0.835 for the federal tax and 19% for Quebec's. From 65, in 2045, the LIF also
    takes back 15% of the federal age amount and gives the credit on 2,000 of pension, both
    at 14% x 0.835."""
    assert 0 < lif < 17_818
    if year < 2045:
        return lif * 0.361175
    return lif * 0.361175 + (0.15 * lif - 2_000) * 0.14 * 0.835


def _pairs(results):
    """(calendar year, previous year, this year) from the first LIF minimum on."""
    pairs = [(START + r.year - 1, prev, r)
             for prev, r in zip(results, results[1:]) if r.lif_withdrawal > 0]
    assert len(pairs) >= 5
    return pairs


def test_an_unneeded_minimum_is_taxed_and_reinvested():
    """The pension of 40,000 covers all spending, so only tax takes a share."""
    for year, prev, r in _pairs(_run()):
        left_lif = prev.lif_balance - r.lif_balance
        assert left_lif == pytest.approx(r.lif_withdrawal, abs=0.01)
        tax = _tax_on_top(40_000, left_lif, year)
        assert tax > 0
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            left_lif - tax, abs=0.01), year


def test_the_minimum_pays_for_spending_before_savings_do():
    """Spending is 60,000 and the pension pays 40,000 of it."""
    for year, prev, r in _pairs(_run(spending=60_000.0, tfsa=300_000.0)):
        left_lif = prev.lif_balance - r.lif_balance
        after_tax = left_lif - _tax_on_top(40_000, left_lif, year)
        to_spending = min(20_000.0, after_tax)
        assert prev.primary_tfsa - r.primary_tfsa == pytest.approx(
            20_000.0 - to_spending, abs=0.01), year
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            after_tax - to_spending, abs=0.01), year
        assert r.solvency_shortfall == pytest.approx(0.0, abs=0.01)
        assert not r.ruined


def test_a_working_owner_pays_tax_on_top_of_the_salary():
    """A LIF opened early pays its minimum while its owner still works."""
    results = _run(birth_year=1980, conversion_year=START, salary=90_000.0,
                   pension=0.0, savings_rate=0.0, retirement_age=75)
    for year, prev, r in _pairs(results):
        left_lif = prev.lif_balance - r.lif_balance
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            left_lif - _tax_on_top_of_90_000(left_lif, year), abs=0.01), year


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
@pytest.mark.parametrize("living_costs", [70_000.0, 90_000.0])
def test_a_working_owner_spends_it_before_borrowing(living_costs, time_step):
    """Living costs exceed the pay, and nobody is retired yet.

    The cash must not be invested while the household borrows for its bills. It
    covers the whole gap in the first case, and only part of it in the second.
    """
    common = dict(birth_year=1980, spouse_birth_year=1985,
                  conversion_year=START, salary=90_000.0, pension=0.0,
                  savings_rate=0.0, retirement_age=75,
                  living_costs=living_costs, time_step=time_step,
                  credit_facility_limit=300_000.0, credit_facility_rate=0.0)
    without = _run(lif=0.0, **common)
    for (year, prev, r), alone in zip(_pairs(_run(**common)), without[1:]):
        gap = alone.solvency_shortfall
        assert gap > 0
        after_tax = r.lif_withdrawal - _tax_on_top_of_90_000(r.lif_withdrawal, year)
        assert (gap < after_tax) == (living_costs == 70_000)
        spent = min(gap, after_tax)
        assert (r.credit_facility_balance - prev.credit_facility_balance
                == pytest.approx(gap - spent, abs=0.01)), year
        assert r.non_reg_balance - prev.non_reg_balance == pytest.approx(
            after_tax - spent, abs=0.01), year
        assert r.forced_withdrawal_to_spending == pytest.approx(spent, abs=0.01), year


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_the_gap_it_pays_counts_every_fhsa_owner(time_step):
    """What the second owner's FHSA received is part of the year's gap (#586)."""
    fhsa_first = AllocationStrategy(
        name='fhsa_first', rrsp_pct=0.0, spousal_rrsp_pct=0.0, tfsa_pct=0.0,
        fhsa_pct=1.0, resp_pct=0.0, non_reg_pct=0.0, spousal_splitting=False)
    common = dict(birth_year=1980, spouse_birth_year=1985,
                  conversion_year=START, salary=90_000.0, pension=0.0,
                  savings_rate=0.12, retirement_age=75, living_costs=90_000.0,
                  credit_facility_limit=500_000.0, credit_facility_rate=0.0,
                  strategy=fhsa_first, fhsa_room=8_000.0, time_step=time_step)
    without = _run(lif=0.0, **common)
    # The first owner's FHSA takes 8,000 of the 10,800 saved, the second the rest.
    assert without[1].contributions['fhsa'] == pytest.approx(10_800)
    for (year, prev, r), alone in zip(_pairs(_run(**common)), without[1:]):
        gap = (alone.solvency_spending_outflow + sum(alone.contributions.values())
               - alone.after_tax_income)
        assert alone.solvency_shortfall == pytest.approx(gap, abs=0.01)
        after_tax = r.lif_withdrawal - r.forced_withdrawal_tax
        assert 0 < after_tax < gap
        assert (r.credit_facility_balance - prev.credit_facility_balance
                == pytest.approx(gap - after_tax, abs=0.01)), year
        assert r.forced_withdrawal_to_spending == pytest.approx(after_tax, abs=0.01)
        assert r.forced_withdrawal_reinvested == pytest.approx(0, abs=0.01)


def _sale_document(short, *, time_step, savings=0, home_sale_costs=None):
    """Both adults work and spend more than they earn. An early LIF is open.

    In 2028 they sell a cottage for ``short`` less than its mortgage. It is not in
    the document when ``short`` is None. ``home_sale_costs`` sells the home too.
    """
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))

    def money(amount):
        return {'amount': amount, 'as_of': doc['as_of']}

    doc['assumptions'].update(
        time_step=time_step, return_model={'type': 'fixed', 'rate': 0.0},
        savings_rate=0.0, inflation=0.0, salary_growth=0.0)
    del doc['assumptions']['emergency_reserve']
    for account in doc['accounts']:
        if account['kind'] == 'lira':
            account.update(owner='p1', balance=money(500_000))
            account['lira'].update(reference_rate=0.06, conversion_date='2026-09-01')
        elif account['kind'] == 'non_reg':
            account.update(balance=money(savings), acb=0)
        elif account['kind'] in ('tfsa', 'rrsp', 'spousal_rrsp'):
            account['balance'] = money(0)
    for debt in doc['liabilities']:
        if debt['kind'] == 'line_of_credit':
            debt.update(limit=300_000, rate=0.0)
    doc['cash_flows'] = []
    doc['household_budget'] = {'annual_living_costs': 160_000}
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = [70]
    if home_sale_costs is not None:
        doc['properties'][0]['sale'] = {
            'year': 2028, 'selling_costs': home_sale_costs}
    if short is not None:
        owner = doc['properties'][0]['owner']
        doc['properties'].append({
            'id': 'cottage', 'owner': owner, 'kind': 'recreational',
            'value': money(100_000), 'acb': 100_000,
            'designated_principal_residence_years': [],
            'sale': {'year': 2028, 'selling_costs': None}})
        doc['liabilities'].append({
            'id': 'cottage_mortgage', 'owner': owner, 'kind': 'mortgage',
            'balance': money(100_000 + short), 'rate': 0.045, 'rate_type': 'fixed',
            'amortization': {'years': 18, 'payment_monthly': 900},
            'renewal_date': '2030-09-01', 'term_start_date': '2023-09-01',
            'collateral': 'cottage'})
    return doc


def _sale_year(short, **kwargs):
    cfg = SimulationConfig.from_dict(
        input_contract.to_internal_config(_sale_document(short, **kwargs)))
    cfg.projection_years = 3
    result = FamilySimulation(cfg).run()[2]
    assert not result.any_retired and result.lif_withdrawal > 0
    return result


@pytest.mark.parametrize("savings", [0, 50_000])
@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_it_does_not_pay_with_cash_the_sale_used(time_step, savings):
    """The sale takes 4,000 of the cash that just arrived, and the rest pays.

    The household borrows the 4,000. Older savings stay where they are, because
    taking them would realize a gain that this step does not price.
    """
    kept = _sale_year(None, time_step=time_step, savings=savings)
    sold = _sale_year(4_000, time_step=time_step, savings=savings)
    assert kept.forced_withdrawal_to_spending > 4_000
    assert sold.forced_withdrawal_to_spending == pytest.approx(
        kept.forced_withdrawal_to_spending - 4_000, abs=0.01)
    assert (sold.credit_facility_balance - kept.credit_facility_balance
            == pytest.approx(4_000, abs=0.01))
    assert sold.non_reg_balance == pytest.approx(kept.non_reg_balance, abs=0.01)
    assert sold.non_reg_acb == pytest.approx(kept.non_reg_acb, abs=0.01)


@pytest.mark.parametrize("savings", [0, 50_000])
@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_it_pays_nothing_when_the_sale_used_it_all(time_step, savings):
    """The whole shortfall is borrowed, and only the sale moves the account.

    With no savings, the sale itself overdraws it. That is #645.
    """
    kept = _sale_year(None, time_step=time_step, savings=savings)
    sold = _sale_year(10_000, time_step=time_step, savings=savings)
    cash = kept.forced_withdrawal_to_spending
    assert 0 < cash < 10_000
    assert sold.forced_withdrawal_to_spending == pytest.approx(0, abs=0.01)
    assert (sold.credit_facility_balance - kept.credit_facility_balance
            == pytest.approx(cash, abs=0.01))
    assert sold.non_reg_balance == pytest.approx(
        kept.non_reg_balance + cash - 10_000, abs=0.01)
    assert sold.non_reg_acb == pytest.approx(
        kept.non_reg_acb + cash - 10_000, abs=0.01)


def test_it_pays_no_more_than_the_sale_of_the_home_leaves():
    """The home is settled before the cash arrives, and leaves the account 4,000
    below zero. The cash fills that hole first, and the rest pays."""
    costs = 4_000 + _sale_year(
        None, time_step='yearly', home_sale_costs=0).principal_sale_proceeds_invested
    sold = _sale_year(None, time_step='yearly', home_sale_costs=costs)
    assert sold.principal_sale_proceeds_invested == pytest.approx(-4_000, abs=0.01)
    after_tax = sold.lif_withdrawal - sold.forced_withdrawal_tax
    assert after_tax > 4_000
    assert sold.solvency_shortfall > 0
    assert sold.forced_withdrawal_to_spending == pytest.approx(
        after_tax - 4_000, abs=0.01)
    assert sold.non_reg_balance == pytest.approx(0, abs=0.01)


def test_the_conversion_year_forces_nothing_out():
    first = _run()[0]
    assert first.lif_balance == 500_000
    assert first.lif_withdrawal == 0
    assert first.non_reg_balance == 0


def test_the_withdrawal_is_counted_once_in_income():
    for _, _, r in _pairs(_run()):
        assert r.drawdown_taxable == 0
        assert r.retirement_income == pytest.approx(40_000 + r.lif_withdrawal, abs=0.01)


def test_monthly_mode_delivers_the_same_cash():
    yearly, monthly = _run(), _run(time_step='monthly')
    assert [r.non_reg_balance for r in monthly] == pytest.approx(
        [r.non_reg_balance for r in yearly], abs=0.01)
    assert monthly[-1].non_reg_balance > 0


def test_the_yearly_check_covers_the_lif():
    from trajectory_invariants import (
        RUN_PATH_INVARIANTS, check_forced_withdrawals_accounted,
    )
    results = _run(spending=60_000.0, tfsa=300_000.0)
    assert check_forced_withdrawals_accounted(results, {'start_year': START}) == []
    assert 'forced_withdrawals_accounted' in RUN_PATH_INVARIANTS
    results[3].forced_withdrawal_to_spending = 0.0
    assert [v.year for v in check_forced_withdrawals_accounted(
        results, {'start_year': START})] == [START + 3]


@pytest.mark.parametrize("balance, adults, told", [
    (38_000, 2, True), (0, 2, False), (38_000, 1, False)])
def test_the_report_says_whose_income_the_lif_is(balance, adults, told):
    import model_fidelity
    members = [{'role': 'primary'}, {'role': 'spouse'}][:adults]
    cfg = {'lira': {'balance': balance}, 'family': {'members': members}}
    ids = {a.id for a in model_fidelity.active_approximations(cfg)}
    assert ('lif_taxed_as_the_first_adults' in ids) == told


def test_every_place_that_names_the_owner_agrees():
    """Until #602, one LIF must not be taxed to two people."""
    from countries.canada.retirement_transition import _KEY_OWNER
    from rules_registered_plans import _LIF_OWNER
    assert _KEY_OWNER['lif_balance'] == _LIF_OWNER
