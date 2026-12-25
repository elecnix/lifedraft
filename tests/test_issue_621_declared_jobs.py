"""Issue #621: a pension estimate counts the earnings the document declares, and no others.

Someone without a job used to be credited with their last salary until 65, and a job that
starts later wasn't counted at all.
"""
import warnings

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from countries.canada.cpp_estimator import build_earnings_for_estimate
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset


def job(amount, start, end=None, name='job'):
    return {'id': name, 'kind': 'employment', 'amount': amount, 'from': start, 'to': end}


def household(jobs):
    """The example's couple on 2026-07-12; the first adult was born in 1980 and stops at 60."""
    doc = _two_generation_subset(_load_example())
    doc['decisions']['income'] = []
    doc['assumptions']['salary_growth'] = 0.02
    person = next(p for p in doc['people'] if p['id'] == 'p1')
    person.update(birth_date='1980-12-15', incomes=jobs)
    next(c for c in doc['decisions']['retirement_age']
         if c['person'] == 'p1')['candidate_ages'] = [60]
    return doc


@pytest.mark.parametrize('jobs', [
    pytest.param([job(60_000, '2020-01-01')], id='running'),
    pytest.param([job(60_000, '2028-01-01')], id='starts later'),
    pytest.param([job(60_000, '2026-09-01')], id='starts later this year'),
    pytest.param([job(60_000, '2020-01-01', '2028-07-01')], id='ends later'),
    pytest.param([job(60_000, '2020-01-01', '2028-01-01'),
                  job(90_000, '2028-01-01', name='next_job')], id='two in a row'),
    pytest.param([job(60_000, '2020-01-01'),
                  job(90_000, '2028-04-01', name='next_job')], id='replaced by another'),
    pytest.param([job(60_000, '2011-01-01', '2015-01-01')], id='ended'),
])
def test_the_earnings_counted_are_the_salary_the_projection_pays(jobs):
    doc = household(jobs)
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    counted = {e.year: e.employment_income for e in build_earnings_for_estimate(
        incomes=jobs, salary_growth=0.02, as_of_year=2026, birth_year=1980, end_age=60,
        as_of_date=doc['as_of'])}
    first = 2026 + 1        # 2026 has a rule of its own for a job already started (#492)
    assert [counted.get(first + i, 0) for i in range(20)] == pytest.approx(
        [r.primary_income for r in results[1:21]])


def test_a_job_counts_by_day_until_its_end():
    counted = build_earnings_for_estimate(
        incomes=[job(36_500, '2011-03-02', '2015-01-11')], salary_growth=0.02,
        as_of_year=2026, birth_year=1980)
    assert [(e.year, round(e.employment_income)) for e in counted] == [
        (2011, 30_500), (2012, 36_500), (2013, 36_500), (2014, 36_500), (2015, 1_000)]


@pytest.mark.parametrize('field, dates', [
    ('from', ('June 2020', None)), ('to', ('2020-01-01', 'June 2030'))])
def test_a_job_date_that_cannot_be_read_is_refused(field, dates):
    """The job used to be left out of the pension without a word."""
    with pytest.raises(ContractAdaptationError) as refusal:
        input_contract.to_internal_config(household([job(60_000, *dates, name='day_job')]))
    unreadable = next(d for d in dates if d and d.startswith('June'))
    assert str(refusal.value) == (
        f"people['p1'].incomes['day_job'].{field} is '{unreadable}', which is not a "
        "YYYY-MM-DD date. The CPP or QPP pension is estimated from the dates of each job, "
        "so this job can't be counted.")


def test_the_date_of_an_income_that_is_not_a_job_does_not_matter():
    """A rent that ended before the document's year isn't in the estimate."""
    rent = {'id': 'rent', 'kind': 'rental', 'amount': 9_000, 'from': 'June 2019',
            'to': '2020-01-01'}
    work = job(60_000, '2020-01-01')
    alone, with_rent = (
        input_contract.to_internal_config(household(incomes))['family']['members'][0]
        for incomes in ([work], [rent, work]))
    assert with_rent['cpp_monthly_estimated'] == alone['cpp_monthly_estimated'] > 0
