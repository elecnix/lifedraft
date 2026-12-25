"""Issue #826: a CPP or QPP pension that is already paid keeps its amount.

The household's file gives the amount received each month, so the reduction for starting
early, or the increase for starting late, is already in it. An estimate at 65 is different:
the start age still changes it.
"""
import warnings
from dataclasses import replace

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from countries.canada.retirement import MemberRetirementData
from countries.canada.retirement_transition import cpp_of_year
from objective import compute_net_benefit, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])


def household(step='yearly', spouse=None, **primary):
    """The example's couple on 2026-07-12: the first adult has stopped working."""
    doc = _two_generation_subset(_load_example())
    doc['assumptions']['time_step'] = step
    doc['decisions']['income'] = []
    for person_id, changes in (('p1', primary), ('p2', spouse)):
        if changes is None:
            continue
        person = next(p for p in doc['people'] if p['id'] == person_id)
        person.update(incomes=[], **changes)
        next(c for c in doc['decisions']['retirement_age']
             if c['person'] == person_id)['candidate_ages'] = [60]
    return doc


def paid(start_date, monthly_amount):
    return {'benefits': {'cpp': {'start_date': start_date, 'monthly_amount': monthly_amount,
                                 'as_of': '2026-07-01'}}}


def estimate(at_65, claim_age):
    return {'entitlements': {'cpp': {'estimated_monthly_at_65': at_65, 'claim_age': claim_age,
                                     'as_of': '2026-07-01'}}}


def run(cfg):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


def pensions(doc):
    return [r.cpp_income for r in run(SimulationConfig.from_dict(
        input_contract.to_internal_config(doc)))[:4]]


@STEPS
@pytest.mark.parametrize('birth_date, start_date, monthly', [
    ('1960-03-14', '2020-04-01', 800),
    ('1961-03-14', '2026-04-01', 1_000),
    ('1954-03-14', '2024-04-01', 1_420),
], ids=['since 60', 'since 65', 'since 70'])
def test_a_pension_already_paid_keeps_its_amount(step, birth_date, start_date, monthly):
    doc = household(step, birth_date=birth_date, **paid(start_date, monthly))
    assert pensions(doc) == pytest.approx([12 * monthly] * 4)


@STEPS
def test_an_estimate_at_65_still_depends_on_the_start_age(step):
    doc = household(step, birth_date='1961-03-14', **estimate(1_000, 67))
    assert pensions(doc) == pytest.approx([0, 0, 14_016, 14_016])  # 24 months at 0.7%


@STEPS
def test_each_spouse_keeps_their_own_kind(step):
    """One is paid since 60, the other has an estimate and starts at 67. Then the reverse."""
    since_60 = dict(birth_date='1960-03-14', **paid('2020-04-01', 800))
    at_67 = dict(birth_date='1961-03-14', **estimate(1_000, 67))
    expected = pytest.approx([9_600, 9_600, 23_616, 23_616])
    assert pensions(household(step, spouse=at_67, **since_60)) == expected
    assert pensions(household(step, spouse=since_60, **at_67)) == expected


@STEPS
def test_a_pension_with_a_date_to_come_starts_in_that_year(step):
    """The first adult turns 68 after the pension starts, in the same year."""
    doc = household(step, birth_date='1960-11-14', **paid('2028-04-01', 1_000))
    assert pensions(doc) == pytest.approx([0, 0, 12_000, 12_000])


MEMBER = {'role': 'primary', 'birth_year': 1960, 'retirement_age': 60,
          'cpp_monthly_paid': 800, 'cpp_paid_since': '2020-04-01'}


def test_another_start_age_does_not_move_a_pension_already_paid():
    assert {cpp_of_year({**MEMBER, 'cpp_start_age': age}, 2026)
            for age in range(60, 71)} == {9_600}


def test_a_pension_already_paid_and_an_estimate_are_refused_together():
    with pytest.raises(ValueError, match='already paid and an estimate at 65'):
        cpp_of_year({**MEMBER, 'cpp_monthly_estimated': 0}, 2026)


def test_the_net_benefit_taxes_the_final_gain_on_top_of_the_pension():
    """The amount counted there is the one received, as it was before."""
    config = SimulationConfig.from_dict(input_contract.to_internal_config(
        household(birth_date='1960-03-14', **paid('2020-04-01', 9_000))))
    results = [replace(run(config)[-1], non_reg_balance=100_000, non_reg_acb=0)]
    cfg = objective_cfg(config)
    received = compute_net_benefit(results, cfg)

    member = next(m for m in cfg['family']['members'] if m['role'] == 'primary')
    member['cpp_monthly_estimated'] = member.pop('cpp_monthly_paid')
    assert compute_net_benefit(results, cfg) == received
    member['cpp_monthly_estimated'] = 0
    assert compute_net_benefit(results, cfg) > received


def test_the_retirement_record_keeps_a_pension_already_paid():
    record = MemberRetirementData.from_dict(
        {**MEMBER, 'earnings_history': [{'year': 2000, 'employment_income': 40_000}]})
    assert record.cpp_annual == 9_600
    assert [record.is_cpp_eligible(year) for year in (2019, 2020)] == [False, True]
    saved = record.to_dict()
    assert cpp_of_year(saved, 2026) == 9_600
    assert MemberRetirementData.from_dict(saved) == record
