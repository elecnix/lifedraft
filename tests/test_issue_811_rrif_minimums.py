"""Issue #811: the minimum a RRIF or a LIF must pay out each year.

The table was too low from age 77 on, and the RRIF rule read it at the age
reached during the year, where the CRA uses the age at the beginning of the year
and asks for nothing in the year the RRIF is set up. ``CRA_FACTORS`` is typed
from the CRA's chart, not from the code, because the yearly check on RRIF
minimums reads the program's own table and can't catch a wrong one.

https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/completing-slips-summaries/t4rsp-t4rif-information-returns/payments/chart-prescribed-factors.html
(column "All other RRIFs", read on 2026-12-25). Circular IC78-18 repeats the
factors in paragraph 14, and gives the age rule in paragraphs 10 and 11.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from countries.canada.locked_in_account import lif_minimum_withdrawal
from countries.canada.retirement import rrif_minimum_withdrawal
from model_fidelity import active_approximations
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import TaxDataProvider
from trajectory_invariants import run_invariant

CRA_FACTORS = {
    71: 0.0528, 72: 0.0540, 73: 0.0553, 74: 0.0567, 75: 0.0582,
    76: 0.0598, 77: 0.0617, 78: 0.0636, 79: 0.0658, 80: 0.0682,
    81: 0.0708, 82: 0.0738, 83: 0.0771, 84: 0.0808, 85: 0.0851,
    86: 0.0899, 87: 0.0955, 88: 0.1021, 89: 0.1099, 90: 0.1192,
    91: 0.1306, 92: 0.1449, 93: 0.1634, 94: 0.1879, 95: 0.2000,
}
START = 2026
EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')


def _member(role, age_reached, rrsp):
    return {'role': role, 'gross_income': 0, 'birth_year': START - age_reached,
            'retirement_age': 60, 'cpp_monthly_estimated': 0,
            'pension_income_annual': 0, 'rrsp_balance': rrsp}


def _run(members, years, time_step='yearly'):
    """Retired people who spend nothing, so only the minimum leaves the RRIF."""
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, house_value=0,
        mortgage_balance=0, margin_available=0, children=[],
        family_members=members, time_step=time_step,
        retirement_data={'spending_target': 0, 'oas_annual_max': 0})
    return FamilySimulation(cfg).run()


def test_the_whole_table_is_the_cra_one():
    for year in (2023, 2024, 2025, 2026):
        rates = TaxDataProvider().get_rrif_min_withdrawal_rates(year)
        assert {a: r for a, r in rates.items() if a >= 71} == CRA_FACTORS


def test_below_71_the_factor_is_the_formula_unrounded():
    rates = TaxDataProvider().get_rrif_min_withdrawal_rates(START)
    young = {a: r for a, r in rates.items() if a < 71}
    assert sorted(young) == list(range(55, 71))
    for age, rate in young.items():
        assert rate == pytest.approx(1 / (90 - age), abs=1e-12), age


@pytest.mark.parametrize("minimum", [rrif_minimum_withdrawal, lif_minimum_withdrawal])
def test_every_age_past_95_uses_20_percent(minimum):
    for age in (95, 96, 104):
        assert minimum(100_000, age) == pytest.approx(20_000)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_one_person_from_77_to_96(time_step):
    """With no return and no spending, each year's withdrawal is by hand.

    In the first year the person turns 77, so is 76 on January 1: 1,000,000 x
    5.98% = 59,800. The next year, at 77: 940,200 x 6.17% = 58,010.34.
    """
    results = _run([_member('primary', 77, 1_000_000)], 20, time_step)
    assert len(results) == 20
    assert results[0].forced_rrif_withdrawal == pytest.approx(59_800, abs=0.01)
    assert results[1].forced_rrif_withdrawal == pytest.approx(58_010.34, abs=0.01)
    opening = 1_000_000.0
    for age_on_january_1, r in zip(range(76, 96), results):
        due = opening * CRA_FACTORS[age_on_january_1]
        assert r.forced_rrif_withdrawal == pytest.approx(due, abs=0.01), age_on_january_1
        opening -= due
        assert r.primary_rrsp == pytest.approx(opening, abs=0.01), age_on_january_1


def test_the_year_the_rrif_is_set_up_owes_nothing():
    """The RRSP becomes a RRIF in the year of the 71st birthday, the third here."""
    forced = [r.forced_rrif_withdrawal
              for r in _run([_member('primary', 69, 100_000)], 5)]
    assert forced[:3] == [0, 0, 0]
    assert forced[3] == pytest.approx(5_280, abs=0.01)
    assert forced[4] == pytest.approx((100_000 - 5_280) * 0.0540, abs=0.01)


@pytest.mark.parametrize("age_reached, factor", [(65, 0.0), (71, 0.0), (72, 0.0528),
                                                 (80, 0.0658)])
def test_the_first_year_of_a_projection(age_reached, factor):
    """Someone past 71 already has a RRIF when the projection starts."""
    first = _run([_member('primary', age_reached, 100_000)], 1)[0]
    assert first.forced_rrif_withdrawal == pytest.approx(100_000 * factor, abs=0.01)


def test_each_spouse_uses_their_own_age():
    """81 and 72 at the start of the year: 100,000 x 7.08% + 200,000 x 5.40%."""
    first = _run([_member('primary', 82, 100_000), _member('spouse', 73, 200_000)], 1)[0]
    assert first.forced_rrif_withdrawal == pytest.approx(7_080 + 10_800, abs=0.01)


def _load(tmp_path, doc):
    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc))
    return input_contract.load_and_map(str(path))


def _document(kind, birth_year, conversion_date=None):
    """The shipped example with one more account of ``kind``, owned by p2."""
    doc = json.loads(EXAMPLE.read_text())
    person = next(p for p in doc['people'] if p['id'] == 'p2')
    person['birth_date'] = f'{birth_year}-09-02'
    lira = next(a for a in doc['accounts'] if a['kind'] == 'lira')
    if kind == 'rrif':
        rrsp = next(a for a in doc['accounts'] if a['id'] == 'p2_rrsp')
        account = {**copy.deepcopy(rrsp), 'id': 'p2_rrif', 'kind': 'rrif'}
        doc['accounts'].append(account)
        return doc
    lira['kind'] = kind
    if conversion_date:
        lira['lira']['conversion_date'] = conversion_date
    return doc


def test_a_document_cannot_declare_an_open_rrif(tmp_path):
    """It is refused, so no open RRIF is ever mistaken for one just set up."""
    with pytest.raises(ContractAdaptationError, match="p2_rrif.*kind='rrif'"):
        _load(tmp_path, _document('rrif', 1950))


@pytest.mark.parametrize("age_reached, conversion_date", [(65, '2026-01-01'),
                                                         (71, None), (80, None)])
def test_a_lif_uses_the_age_at_the_beginning_of_the_year(
        age_reached, conversion_date, tmp_path):
    """From the year after the LIF opens in the program, whatever its owner's age."""
    mapped = _load(tmp_path, _document('lif', START - age_reached, conversion_date))
    results = FamilySimulation(SimulationConfig.from_dict(mapped)).run()
    for i in (1, 2, 3):
        age = age_reached + i - 1
        factor = 1 / (90 - age) if age < 71 else CRA_FACTORS[age]
        assert results[i].lif_withdrawal == pytest.approx(
            results[i - 1].lif_balance * factor, abs=0.01), age


def test_the_yearly_check_does_not_share_the_rules_age():
    """A rule that read the table one year late would be caught."""
    results = _run([_member('primary', 85, 1_000_000)], 3)
    ctx = {'start_year': START, 'primary_birth_year': START - 85}
    assert run_invariant('rrif_minimum_fires_from_71', results, ctx) == []
    results[2].drawdown_taxable = results[1].primary_rrsp * CRA_FACTORS[85]
    found = run_invariant('rrif_minimum_fires_from_71', results, ctx)
    assert [v.year for v in found] == [START + 2]


@pytest.mark.parametrize("spouse_birth, horizon_age, told", [
    (1955, 90, True), (1955, None, True), (1950, 90, False), (1955, 71, False)])
def test_the_report_says_the_younger_spouses_age_is_not_used(
        spouse_birth, horizon_age, told):
    """Only for a couple of different ages, whose older member reaches 72."""
    cfg = {'family': {'members': [{'role': 'primary', 'birth_year': 1950},
                                  {'role': 'spouse', 'birth_year': spouse_birth}]},
           'assumptions': {} if horizon_age is None else {'horizon_age': horizon_age}}
    active = {a.id for a in active_approximations(cfg)}
    assert ('rrif_minimum_ignores_younger_spouse_election' in active) == told
