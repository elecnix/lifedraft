"""Issues #325 and #329: a year of work is taxed with the whole return.

The amounts are worked out by hand from the figures of 2026: a basic amount of 16,452 and an
employment amount of 1,501 on the federal return, each worth 14%, and 18,952 in Quebec and
12,989 in Ontario. The household has no debt, no investment and no budget, so what is left of
its pay is the pay less the tax.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from countries.canada.adapter import CanadaAdapter  # noqa: E402
from simulation import FamilySimulation  # noqa: E402
from simulation_config import SimulationConfig  # noqa: E402


def _simulate(*pays, province='quebec', time_step='yearly', children=(), savings_rate=0.0,
              properties=(), private_loans=(), spouse=None, **first_adult):
    members = [{'role': role, 'id': role, 'birth_year': 1985, 'gross_income': pay,
                'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0}
               for role, pay in zip(('primary', 'spouse'), pays)]
    members[0].update(first_adult)
    members[-1].update(spouse or {})
    cfg = SimulationConfig(
        projection_years=1, house_value=0, mortgage_balance=0, mortgage_rate=0.0,
        amortization_years=25, margin_available=0, savings_rate=savings_rate, living_costs=0.0,
        start_year=2026, province=province, investment_return=0.0, salary_growth=0.0,
        time_step=time_step, family_members=members, children=list(children),
        properties=list(properties), private_loans=list(private_loans))
    simulation = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
    return simulation, simulation.run()[0]


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('province, pay, tax', [
    ('quebec', 10_000, 0.0),       # under both basic amounts
    ('quebec', 16_000, 0.0),
    ('ontario', 10_000, 0.0),
    ('quebec', 60_000, 11_024.93),  # 4,995.46 federal and 6,029.47 in Quebec
    ('ontario', 165_000, 47_410.95),  # with 3,733.79 of surtax
])
def test_pay_owes_what_its_return_says(province, pay, tax, time_step):
    _, year = _simulate(pay, province=province, time_step=time_step)
    assert pay - year.after_tax_income == pytest.approx(tax, abs=0.011)


def test_each_of_two_workers_has_their_own_basic_amounts():
    _, year = _simulate(60_000, 14_000)
    assert 74_000 - year.after_tax_income == pytest.approx(11_024.93, abs=0.011)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_child_who_earns_10000_keeps_it_all(time_step):
    child = {'name': 'child_a', 'id': 'child_a', 'birth_year': 2008, 'gross_income': 10_000,
             'tfsa_room_accumulated': 50_000}
    simulation, _ = _simulate(60_000, children=[child], savings_rate=0.10, time_step=time_step)
    account = simulation._state.jurisdiction_state['canada']['child_accounts'][0]
    assert account['tfsa_balance'] == pytest.approx(1_000.00, abs=0.005)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('kind, tax', [
    ('employment', 2_955.01),
    ('self_employment', 3_130.48),
    ('ei', 3_130.48),              # 1,501 x 14% x 83.5% = 175.47 more than for pay
])
def test_only_pay_from_an_employer_earns_the_employment_credit(kind, tax, time_step):
    _, year = _simulate(0, time_step=time_step, income_segments=[
        {'kind': kind, 'amount': 30_000, 'from': '2026-01-01', 'to': '2027-01-01'}])
    # Their own rule charges the contributions of the self-employed (#978).
    from simulation import _self_employed_contribution_stack
    contributions = _self_employed_contribution_stack(
        30_000 if kind == 'self_employment' else 0.0, 'quebec', 2026)
    assert 30_000 - contributions - year.after_tax_income == pytest.approx(tax, abs=0.011)


RETIRED = {'birth_year': 1955, 'retirement_age': 65}
#: (20,000 - 16,452) x 14% x 83.5% of federal tax, and 14% of 20,000 in Quebec: a retired owner
#: gets no Quebec basic amount until their pension is taxed too (#329).
RENT_TAX_OF_A_RETIREE = 414.76 + 2_800.00


def _rental(**owners):
    return [{'id': 'rental', 'kind': 'rental', 'value': 300_000, 'acb': 300_000,
             'net_equity': 300_000,
             'owner_roles': owners,
             'rental': {'gross_rent_annual': 25_000, 'expenses_annual': 5_000,
                        'mortgage_interest_annual': 0.0, 'owner_roles': owners}}]


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('spouse_pay, spouse, spouse_tax', [
    (0, RETIRED, 0.0),             # both retired
    (60_000, {}, 11_024.93),       # a mixed year
])
def test_a_retired_owner_of_a_rental_pays_what_they_paid_before(
        spouse_pay, spouse, spouse_tax, time_step):
    _, year = _simulate(0, spouse_pay, time_step=time_step, properties=_rental(primary=1.0),
                        spouse=spouse, **RETIRED)
    assert 20_000 + spouse_pay - year.after_tax_income == pytest.approx(
        RENT_TAX_OF_A_RETIREE + spouse_tax, abs=0.011)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_workers_rent_is_on_their_return_and_a_loss_lowers_their_pay(time_step):
    _, year = _simulate(40_000, time_step=time_step, properties=_rental(primary=1.0))
    assert 60_000 - year.after_tax_income == pytest.approx(11_024.93, abs=0.011)
    losing = _rental(primary=1.0)
    losing[0]['rental']['mortgage_interest_annual'] = 30_000  # 10,000 more than the rent leaves
    _, year = _simulate(40_000, time_step=time_step, properties=losing)
    assert 30_000 - year.after_tax_income == pytest.approx(2_955.01, abs=0.011)


def test_two_workers_share_quebecs_credit_and_a_worker_beside_a_retiree_goes_without():
    """The worker of 66 is paid 20,000 and the other one, 40, is paid 15,000. Together, they
    earn less than 42,955, so the age amount of 3,986 is whole. It ends the 146.72 that is left
    of Quebec's tax. Federal tax is 0: the age amount of 9,208 counts there too."""
    worker = {'birth_year': 1960, 'retirement_age': 70}
    _, year = _simulate(20_000, 15_000, **worker)
    assert 35_000 - year.after_tax_income == pytest.approx(0.0, abs=0.005)
    # In a mixed year, the worker's return can't know the pensions of the other one (#797).
    _, year = _simulate(20_000, 0, spouse=RETIRED, **worker)
    assert 20_000 - year.after_tax_income == pytest.approx(146.72, abs=0.005)


def test_random_working_couples_owe_what_their_two_returns_say():
    """Pay, a business, benefits and a rental, with random ages, in both provinces."""
    import random

    from countries.canada.tax_return import Adult, TaxReturn
    from countries.canada.withdrawal_tax import Income
    rng = random.Random(325)
    for household in range(200):
        province = rng.choice(['quebec', 'ontario'])
        born = [rng.randint(1955, 2000) for _ in range(2)]
        pays = [rng.choice([0, rng.uniform(0, 40_000), rng.uniform(0, 300_000)]) for _ in born]
        benefits = rng.choice([0.0, rng.uniform(1, 40_000)])
        rent = rng.uniform(-20_000, 40_000)
        properties = _rental(spouse=1.0)
        properties[0]['rental']['mortgage_interest_annual'] = 20_000 - rent
        first = {}
        if benefits:
            first['income_segments'] = [{'kind': 'ei', 'amount': benefits,
                                         'from': '2026-01-01', 'to': '2027-01-01'}]
        _, year = _simulate(
            *pays, province=province, time_step=rng.choice(['yearly', 'monthly']),
            properties=properties, spouse={'birth_year': born[1], 'retirement_age': 95},
            birth_year=born[0], retirement_age=95, **first)
        incomes = {'primary': Income(other=benefits) if benefits else Income(pay=pays[0]),
                   'spouse': Income(pay=pays[1], rent=max(0.0, rent),
                                    other_deductions=max(0.0, -rent))}
        lines = TaxReturn(2026, province, {role: Adult(2026 - year_of_birth) for role, year_of_birth
                                           in zip(incomes, born)}).lines(incomes)
        cash = (benefits or pays[0]) + pays[1] + rent
        assert cash - year.after_tax_income == pytest.approx(
            sum(line.total_tax for line in lines.values()), abs=0.005), household


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_interest_of_a_loan_between_two_workers_is_on_both_returns(time_step):
    """Both are paid 60,000, and the spouse pays the first adult 5,000 on a loan used to
    invest. By hand, the lender owes 12,830.81 on 65,000 and the borrower 9,410.26 on 55,000."""
    loan = {'id': 'loan', 'lender': 'primary', 'borrower': 'spouse', 'principal': 100_000,
            'rate': 0.05, 'use': 'investment', 'repayment': 'amortizing', 'interest': 'paid'}
    _, year = _simulate(60_000, 60_000, time_step=time_step, private_loans=[loan])
    assert 120_000 - year.after_tax_income == pytest.approx(12_830.81 + 9_410.26, abs=0.011)


def test_an_income_smaller_than_the_pay_it_holds_is_refused():
    from countries.canada.tax_return import tax_alone
    from simulation import AdultYear
    from tax_schedule import TaxSchedule
    year = AdultYear({}, income=50_000, employment=60_000)
    with pytest.raises(ValueError, match='other of alone must be zero or more, got -10000'):
        tax_alone(TaxSchedule('quebec', 2026, True, 0.02), 2026, {}, year.on_the_return())
