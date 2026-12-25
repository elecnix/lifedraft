"""Issue #621: a QPP or CPP estimate counts the person's real career, month by month.

The amounts are worked out by hand from the plans' own rules. In 2026 money:
- a full base pension is 25% of the average ceiling of 2022 to 2026, 69,180: 1,441.25 a month;
- the first additional plan pays 8.33% of the best 480 months since 2019, over 480;
- the second pays 33.33% of the same for earnings between the two ceilings since 2024.
Sources: Act respecting the Québec Pension Plan, ss. 101, 116.1 to 116.4 and 120,
https://www.legisquebec.gouv.qc.ca/en/document/cs/R-9
"""
import warnings

import pytest

import input_contract
import model_fidelity
from countries.canada.adapter import CanadaAdapter
from countries.canada.cpp_estimator import EarningsEntry, compute_benefit_estimate
from countries.canada.retirement import MemberRetirementData
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])
FULL_BASE = 1_441.25
CEILING = 1_000_000     # more than any year's ceiling


def earned(first, last, amount=CEILING):
    return [{'year': y, 'employment_income': amount} for y in range(first, last + 1)]


def household(birth_date, history, step='yearly', province='quebec', incomes=()):
    """The example's couple on 2026-07-12. The first adult's career is their earnings
    history; the second adult never worked."""
    doc = _two_generation_subset(_load_example())
    doc['assumptions']['time_step'] = step
    doc['decisions']['income'] = []
    first, second = (next(p for p in doc['people'] if p['id'] == i) for i in ('p1', 'p2'))
    first.update(birth_date=birth_date, incomes=list(incomes), earnings_history=history)
    first['residency']['province'] = province
    second['incomes'] = []
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = [60]
    return input_contract.to_internal_config(doc)


def pension(cfg):
    """The first pension the household receives, per month."""
    config = SimulationConfig.from_dict(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    return next(r.cpp_income for r in results if r.cpp_income) / 12


@STEPS
@pytest.mark.parametrize('birth_date, history, amount', [
    # 564 months from January 1980 to December 2026, all at the ceiling. Additional plans:
    # 0.15 + 0.30 + 0.50 + 0.75 + 4 years, then bands of 4,700, 9,900 and 10,400.
    pytest.param('1961-12-15', earned(1980, 2026), FULL_BASE + 68.43 + 16.66, id='full career'),
    # The same career, but the period ends in January 2026: one month of 2026 counts.
    pytest.param('1961-01-15', earned(1979, 2026), FULL_BASE + 57.43 + 10.52,
                 id='full career, born in January'),
    # The period starts in January 1991, so 9 of the 10 years count: 108 months. Quebec
    # leaves out 15% of 564 months, rounded up to 85.
    pytest.param('1972-12-15', earned(1990, 1999) + earned(2000, 2025, 0),
                 FULL_BASE * 108 / 479, id='ten years, born in December'),
    # The period starts in February 1990: 11 months of 1990 count too.
    pytest.param('1972-01-15', earned(1990, 1999) + earned(2000, 2025, 0),
                 FULL_BASE * 119 / 479, id='ten years, born in January'),
])
def test_the_pension_paid_follows_the_career(step, birth_date, history, amount):
    assert pension(household(birth_date, history, step)) == pytest.approx(amount, abs=0.006)


@STEPS
def test_the_federal_plan_leaves_out_96_months_at_most(step):
    cfg = household('1972-12-15', earned(1990, 1999) + earned(2000, 2025, 0), step, 'ontario')
    assert pension(cfg) == pytest.approx(FULL_BASE * 108 / 468, abs=0.006)


@pytest.mark.parametrize('first, last, birth_date, cpp, qpp', [
    (1950, 1998, '1932-12-15', 1, 1),
    (1966, 1998, '1933-12-15', 1, 1),               # already 18 when the plans began
    (1966, 1998, '1950-12-15', 360 / 468, 360 / 479),   # the same years, stopped at 48
    (1966, 1966, '1947-12-15', 12 / 468, 12 / 479),
    (1990, 1999, '1972-12-15', 108 / 468, 108 / 479),
    (1966, 2005, '1941-12-15', 1, 1),
])
def test_the_careers_of_the_issue(first, last, birth_date, cpp, qpp):
    years = [EarningsEntry(y, CEILING) for y in range(first, last + 1)]
    for plan, share in (('cpp', cpp), ('qpp', qpp)):
        estimate = compute_benefit_estimate(years, birth_date, plan, 2026)
        assert estimate.base == pytest.approx(FULL_BASE * share, abs=0.006)


def test_a_full_career_ending_in_2026_gives_the_published_maximum():
    """1,507.65 a month for a pension that starts in January 2026, in both plans:
    https://www.retraitequebec.gouv.qc.ca/en/2026-benefits-amounts-key-data
    https://www.canada.ca/en/services/benefits/publicpensions/cpp/payment-amounts.html"""
    years = [EarningsEntry(y, CEILING) for y in range(1978, 2026)]
    for plan in ('cpp', 'qpp'):
        estimate = compute_benefit_estimate(years, '1960-12-15', plan, 2026)
        assert (estimate.base, estimate.first_additional, estimate.second_additional) == (
            1_441.25, 56.43, 9.97)
        assert estimate.monthly_at_65 == 1_507.65


def test_an_estimate_needs_a_birth_date():
    with pytest.raises(TypeError, match='birth_date'):
        compute_benefit_estimate([EarningsEntry(2020, 50_000)], plan='qpp', price_year=2026)


def test_null_zero_and_undeclared_years_give_the_same_pension():
    worked = earned(2000, 2010, 50_000)
    amounts = {pension(household('1980-12-15', worked + rest))
               for rest in ([], earned(2011, 2025, None), earned(2011, 2025, 0))}
    assert len(amounts) == 1


def test_the_report_names_the_years_without_declared_earnings():
    """Those years count as zero, which is too low for someone who worked in them."""
    job = {'id': 'job', 'kind': 'employment', 'amount': 60_000, 'from': '2015-03-01', 'to': None}
    cfg = household('1980-12-15', earned(2003, 2010, 40_000) + earned(2011, 2012, None),
                    incomes=[job])
    caveat = next(a for a in model_fidelity.to_dict(cfg)['approximations']
                  if a['id'] == 'pension_years_without_declared_earnings')
    assert caveat['direction'] == 'understates'
    text = '\n'.join(model_fidelity.render_text(cfg))
    assert 'primary: 1999 to 2002, 2013 to 2014' in text
    assert 'spouse: 19' not in text and 'spouse: 20' not in text   # never worked: no estimate


def test_the_report_says_nothing_when_every_year_is_declared():
    cfg = household('1972-12-15', earned(1991, 1999) + earned(2000, 2025, None))
    assert not any(a['id'] == 'pension_years_without_declared_earnings'
                   for a in model_fidelity.to_dict(cfg)['approximations'])


def test_a_retirement_record_with_earnings_and_no_amount_is_refused():
    record = {'birth_year': 1970, 'earnings_history': earned(2000, 2010, 50_000)}
    with pytest.raises(ValueError, match='earnings_history but no CPP or QPP amount'):
        MemberRetirementData.from_dict(record)
    kept = MemberRetirementData.from_dict({**record, 'cpp_monthly_estimated': 400})
    assert kept.cpp_monthly_estimated == 400
