"""Issue #894: the beneficiary of an RESP is a TAXPAYER, so an EAP it receives
is taxed at ITS OWN marginal rate, computed from its own declared income.

The two symptoms this pins, both measured on `main` before the fix:

1. `assumptions.resp.lump_sum_eap_tax_rate` and `eap_taxable_portion` were declared,
   mapped and reported, and the study-window path used neither: the same
   contract with `lump_sum_eap_tax_rate` at 0.0 and at 0.99 produced IDENTICAL
   trajectories, and no year ever charged a cent of EAP tax -- a plan paying
   $79,670 of EAP paid it out gross.
2. A child's declared income never reached the projection: from $6,000 to
   $60,000, terminal assets were identical.

One cause: nothing computed the beneficiary's tax, so nothing could tax the
withdrawal, and the fact that decides that tax (the beneficiary's income) was
read by nobody.

Fabricated round numbers, role-based names (DP#4/DP#15).
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.resp_rules import resp_eap_tax_on_payment
from countries.canada.tax_calc import projected_income_tax
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import default_tax_provider

START_YEAR = 2026
PRIMARY_BIRTH = 1980
CHILD_BIRTH = 2008  # age 18 in START_YEAR -> the study window opens at year 0
PROVINCE = 'qc'


def _one_child_config(*, child_income=0.0, eap_taxable_portion=None,
                      resp_balance=60_000, projection_years=8) -> dict:
    """One household with a single RESP beneficiary; ONLY the keyword's fact
    differs between two calls, so a difference in the output can only come
    from it (DP#17: both sides of one threshold, one contract)."""
    assumptions = {
        'start_year': START_YEAR,
        'projection_years': projection_years,
        'investment_return': 0.05,
        'salary_growth': 0.0,
        'frozen_brackets': True,
        'resp_study_start_age': 18,
        'resp_study_duration_years': 4,
        'resp_used_for_education': True,
    }
    if eap_taxable_portion is not None:
        assumptions['resp_eap_taxable_portion'] = eap_taxable_portion
    return {
        'family': {
            'members': [
                {'role': 'primary', 'birth_year': PRIMARY_BIRTH,
                 'gross_income': 100_000, 'retirement_age': 65,
                 'rrsp_room_accumulated': 20_000,
                 'tfsa_room_accumulated': 10_000},
            ],
            'children': [{'name': 'child_a', 'birth_year': CHILD_BIRTH,
                          'gross_income': child_income}],
        },
        'accounts': {
            'resp_current_balance': resp_balance,
            'resp_used_for_education': True,
        },
        'assumptions': assumptions,
        'property': {
            'house_value': 400_000, 'mortgage_balance': 200_000,
            'mortgage_rate': 0.05, 'amortization_years': 20,
            'margin_available': 0, 'ltv_max': 0.80,
        },
        'savings': {'rate': 0.15},
        'tax': {'province': 'qc'},
    }


def _run(cfg: dict):
    sim_cfg = SimulationConfig.from_dict(cfg)
    sim = FamilySimulation(sim_cfg, adapter=CanadaAdapter(sim_cfg),
                           use_readvanceable=False, deduct_later=False)
    return sim.run()


def _run_without_eap_tax(cfg: dict):
    """The same fold with the EAP tax not charged, for the outflow comparison.

    `eap_taxable_portion` can no longer be declared below 1.0 (that is the point
    of the refusal), so the no-tax counterfactual is built by patching the pure
    rule the fold calls -- NOT by a config value the engine would (rightly)
    refuse."""
    import countries.canada.resp_rules as rules

    original = rules.resp_eap_tax_on_payment
    rules.resp_eap_tax_on_payment = lambda *a, **k: 0.0
    try:
        results = _run(cfg)
    finally:
        rules.resp_eap_tax_on_payment = original
    return results


def _study_years(results):
    """The years that actually paid an EAP (the study window, #578)."""
    return [r for r in results if r.resp_eap_paid > 0]


def _brackets():
    """The combined brackets the projection prices the start year with."""
    return default_tax_provider().get_combined_brackets(
        START_YEAR, province=PROVINCE)


# ============================================================================
# The pure rule (unit): an EAP's tax is the tax the beneficiary's own return
# already charged, plus the slice the payment adds -- not a flat declared rate.
# ============================================================================

def test_eap_tax_is_the_increment_the_payment_adds_to_the_beneficiary_return():
    """$0 of income + a $10,000 EAP = the tax on $10,000 -- no more.

    The first dollar of the EAP starts at the beneficiary's own taxable income,
    so the payment is priced where it actually lands. The figure is NOT
    ``eap * lump_sum_eap_tax_rate``: it is the projection's own tax seam
    (``projected_income_tax``, #530), which -- like every adult's tax in the
    fold -- applies the federal credits and prices provincial tax without the
    Quebec personal credit. That gap pushes the conservative way (it never
    under-taxes a withdrawal) and is declared in RESP_MODEL_APPROXIMATIONS."""
    tax = resp_eap_tax_on_payment(
        10_000, 1.0, 0.0, tax_year=START_YEAR, province=PROVINCE)
    assert tax == pytest.approx(
        projected_income_tax(10_000, tax_year=START_YEAR, province=PROVINCE)
        - projected_income_tax(0, tax_year=START_YEAR, province=PROVINCE))
    assert tax > 0.0, (
        "a $10,000 EAP at an income of $0 must still be priced: the province's "
        "tax on it is real, and pricing it at zero is the bug #894 fixes")
    assert tax < 10_000 * 0.15, "the payment is not priced at a flat declared rate"


def test_eap_tax_rises_with_the_beneficiary_income_and_stays_in_its_own_bracket():
    """A beneficiary earning $60,000 pays far more tax on the same EAP than one
    earning nothing -- Canada has no joint filing, so the parents' bracket is
    not the benchmark."""
    low = resp_eap_tax_on_payment(
        10_000, 1.0, 0.0, tax_year=START_YEAR, province=PROVINCE)
    high = resp_eap_tax_on_payment(
        10_000, 1.0, 60_000, tax_year=START_YEAR, province=PROVINCE)
    assert high > low
    # The incremental spelling (tax on income + slice, less tax on income)
    # prices the slice at the rate it actually lands in.
    expected = (projected_income_tax(70_000, tax_year=START_YEAR, province=PROVINCE)
                - projected_income_tax(60_000, tax_year=START_YEAR, province=PROVINCE))
    assert high == pytest.approx(expected)


def test_the_declared_taxable_portion_is_refused_unless_it_is_the_whole_eap():
    """BRANCH 2 of `refuse_non_statutory_eap_terms`: any fraction but 1.0.

    The pure rule still takes whatever base it is handed (it is a pure function
    over its arguments), but the CONFIG refuses every fraction -- not coerced to
    the default and not honoured as a "lens" -- and the message must carry the
    LAW, not our opinion, or the household has no way to check the refusal."""
    for refused in (0.60, 0.0, 0.5, 0.99):
        with pytest.raises(ValueError, match="the law taxes the WHOLE EAP") as refusal:
            SimulationConfig.from_dict(
                {'assumptions': {'resp_eap_taxable_portion': refused}})
        message = str(refusal.value)
        assert 'RC4092' in message, 'the refusal must cite the guide'
        assert 'canada.ca' in message, 'the refusal must carry the address'
        assert 'p. 5' in message and 'p. 6' in message, 'the refusal must cite the pages'
        assert 'Declare 1.0' in message, 'the refusal must name the fix'

    # 1.0 -- the law's value -- is accepted, and is what absence resolves to.
    assert SimulationConfig.from_dict(
        {'assumptions': {'resp_eap_taxable_portion': 1.0}}
    ).resp_eap_taxable_portion == 1.0


def test_a_missing_taxable_portion_is_refused_not_defaulted_silently():
    """BRANCH 1: an explicit `None` is ABSENCE, and absence must fail loudly
    rather than be coerced into the default (DP#13/#32)."""
    with pytest.raises(ValueError, match='eap_taxable_portion is required') as refusal:
        SimulationConfig.from_dict(
            {'assumptions': {'resp_eap_taxable_portion': None}})
    assert 'RC4092' in str(refusal.value)


def test_a_missing_lump_sum_eap_rate_is_refused_not_priced_free():
    """BRANCH 3: the whole-plan lump rate, when explicitly None, is refused
    rather than priced at zero (DP#32)."""
    with pytest.raises(
            ValueError,
            match='lump_sum_eap_tax_rate is required') as refusal:
        SimulationConfig.from_dict(
            {'assumptions': {'resp_lump_sum_eap_tax_rate': None}})
    assert 'silent zero' in str(refusal.value)


def test_the_lump_sum_eap_rate_is_refused_below_the_computable_floor():
    """BRANCH 4: `lump_sum_eap_tax_rate` prices a HYPOTHETICAL whole-plan EAP
    (the terminal RESP a declared estate plan pays out, #489, and the sweep
    anchor). It may not be declared below what the tax system charges even on
    the FIRST dollar of taxable income: no beneficiary owes less.

    The floor is COMPUTED from the tax table, never a constant copied into this
    test -- so the day the rates change, this test follows them instead of going
    quietly stale."""
    from countries.canada.resp_rules import lump_sum_eap_rate_floor

    floor = lump_sum_eap_rate_floor(START_YEAR, PROVINCE)
    # The floor is the province's tax on the first dollar: strictly positive,
    # and strictly below the city-wide combined first-bracket rate (whose
    # federal half the credits absorb at #530's seam).
    assert 0.0 < floor < _brackets()[0]['rate']

    for refused in (floor / 2, floor - 0.001, 0.0):
        with pytest.raises(
                ValueError,
                match='under-taxes every beneficiary') as refusal:
            SimulationConfig.from_dict(
                {'assumptions': {'resp_lump_sum_eap_tax_rate': refused}})
        assert f'{floor:.4f}' in str(refusal.value), (
            'the refusal must name the floor it computed')

    accepted = SimulationConfig.from_dict(
        {'assumptions': {'resp_lump_sum_eap_tax_rate': floor}})
    assert accepted.resp_lump_sum_eap_tax_rate == pytest.approx(floor)
    # The engine default still clears its own floor.
    assert SimulationConfig().resp_lump_sum_eap_tax_rate >= floor


def test_the_pure_rule_refuses_any_portion_but_the_whole_eap():
    """THE consumption-point guard (issue #894 review): the refusal sits where
    the EAP is actually priced, so no construction path can slip past it.

    The schema warns a contract author and the loader refuses a document; a
    `dataclasses.replace(config, resp_eap_taxable_portion=0.6)` -- or plain
    attribute assignment -- passes through neither. This is the third layer,
    the one on the path where the number is produced."""
    with pytest.raises(ValueError, match='eap_taxable_portion'):
        resp_eap_tax_on_payment(
            10_000, None, 45_000, tax_year=START_YEAR, province=PROVINCE)
    for refused in (0.6, 0.0, 0.5, -0.1, 1.5):
        with pytest.raises(ValueError,
                           match='refused at the point the EAP is priced'):
            resp_eap_tax_on_payment(
                10_000, refused, 45_000,
                tax_year=START_YEAR, province=PROVINCE)


def test_a_config_built_without_from_dict_is_still_refused_when_it_is_priced():
    """The end-to-end half of the same guard: a config that never met the
    schema or the loader still cannot under-tax an EAP, because the fold's own
    calculation refuses the value."""
    import dataclasses

    good = SimulationConfig.from_dict(_one_child_config(child_income=45_000))
    broken = dataclasses.replace(good, resp_eap_taxable_portion=0.6)
    sim = FamilySimulation(broken, adapter=CanadaAdapter(broken),
                           use_readvanceable=False, deduct_later=False)
    with pytest.raises(ValueError, match='refused at the point the EAP is priced'):
        sim.run()


def test_an_eap_payment_of_zero_adds_no_tax():
    """The "the payment changes nothing" branch: no payment -> 0.0. A modelled
    zero (nothing was withdrawn), not a defaulted one. The portion is still
    checked FIRST, so an illegal value is refused whatever the payment is."""
    assert resp_eap_tax_on_payment(
        0.0, 1.0, 45_000, tax_year=START_YEAR, province=PROVINCE) == 0.0
    with pytest.raises(ValueError, match='refused at the point the EAP is priced'):
        resp_eap_tax_on_payment(
            0.0, 0.0, 45_000, tax_year=START_YEAR, province=PROVINCE)


def test_the_engine_default_taxable_portion_is_the_whole_eap():
    """The contradiction this issue settles, pinned as data, from the LAW and
    not from our two files.

    CRA guide RC4092(E) Rev. 26, *Registered Education Savings Plans (RESPs)*,
    <https://www.canada.ca/en/revenue-agency/services/forms-publications/publications/rc4092/registered-education-savings-plans-resps.html>:

      p. 5: "Beneficiaries generally receive the contributions and the EAPs
      from the promoter. They have to include the EAPs in their income for the
      year in which they receive them. However, they do not have to include
      the contributions they receive in their income."

      p. 6: "The CESG and accumulated earnings will be part of the EAPs paid
      out of the RESP to the beneficiary."

    There is no fraction in the guide. The EAP IS the grants plus the earnings,
    all of it goes on the beneficiary's return, and the contributions leave the
    plan separately (this engine pays them as ``resp_pse_paid``, tax-free). So
    the law's value is 1.0, the only value the config accepts, and the 0.60 this
    engine used to default to invented a tax-free 40% INSIDE an EAP."""
    cfg = SimulationConfig()
    assert cfg.resp_eap_taxable_portion == 1.0
    assert SimulationConfig.from_dict({}).resp_eap_taxable_portion == 1.0


# ============================================================================
# Integration: the fold charges the tax, and the beneficiary's declared income
# reaches it (symptoms 1 and 2, measured through the engine).
# ============================================================================

def test_the_eap_tax_appears_instead_of_zero():
    """Symptom 1: a beneficiary who works during the study window is taxed on
    the EAP, and the tax is surfaced per year."""
    results = _run(_one_child_config(child_income=45_000))
    study = _study_years(results)
    assert len(study) == 4, "the 4-year study window must pay an EAP each year"
    assert all(r.resp_eap_tax > 0 for r in study), (
        "the EAP was paid out untaxed at a beneficiary with a $45,000 income")
    # Before the fix this figure did not exist at all and the AIP tax --
    # the ONLY RESP tax the engine charged -- stayed 0.00 forever, which is
    # what made the omission invisible.
    assert sum(r.resp_eap_tax for r in study) > 1_000


def test_the_declared_child_income_changes_the_terminal_assets():
    """Symptom 2 (the issue's own measurement): two contracts identical except
    the beneficiary's declared income must not produce the same wealth."""
    poor = _run(_one_child_config(child_income=6_000))
    rich = _run(_one_child_config(child_income=60_000))

    assert poor[-1].total_assets != rich[-1].total_assets, (
        "a child's declared income still does not reach the projection: "
        "$6,000 and $60,000 produced identical terminal assets")
    assert rich[-1].total_assets < poor[-1].total_assets, (
        "the higher-income beneficiary owes more tax on the same EAP")
    assert (sum(r.resp_eap_tax for r in rich)
            > sum(r.resp_eap_tax for r in poor))


def test_the_eap_tax_is_an_outflow_not_a_reallocation():
    """The charge leaves the household for the CRA: in the study year the
    household is strictly poorer, and the whole of it is gone rather than being
    reinvested through #569's room-filling rule (DP#18 money conservation).

    (The gap is an inequality, not an exact cash identity: with a smaller
    withdrawal the year's own savings flow keeps RRSP room whose deduction is
    worth the primary's rate, which is a second-order effect of the same
    scenario.)"""
    charged = _run(_one_child_config(child_income=45_000))
    assert sum(r.resp_eap_tax for r in charged) > 0
    study = _study_years(charged)[0]
    assert study.resp_eap_tax > 0

    uncharged = _run_without_eap_tax(_one_child_config(child_income=45_000))
    assert sum(r.resp_eap_tax for r in uncharged) == 0
    assert study.total_assets < uncharged[0].total_assets
    assert uncharged[0].total_assets - study.total_assets >= study.resp_eap_tax
    assert charged[-1].total_assets != uncharged[-1].total_assets


def test_the_tax_is_charged_on_the_declared_base_at_the_declared_income():
    """The fold's figure is the pure rule's figure -- one spelling (DP#9).

    The tax is charged on the year's EAP and the beneficiary's declared income,
    grown by the same salary curve the child's own savings path uses."""
    results = _run(_one_child_config(child_income=45_000))
    first = _study_years(results)[0]
    assert first.resp_eap_tax == pytest.approx(resp_eap_tax_on_payment(
        first.resp_eap_paid, 1.0, 45_000,
        tax_year=START_YEAR, province=PROVINCE), abs=0.01)


def test_a_beneficiary_with_no_declared_income_is_taxed_on_the_engine_seam():
    """NOT a silent zero: a student who declares NO income still has a
    COMPUTED tax -- priced on the same seam every adult is priced on, and far
    below a working student's -- and the EAP still pays out and winds the plan
    down. The fix must not eat the plan.

    The figure is not $0 because the projection's tax seam (projected_income_tax,
    #530) applies the federal credits and does not apply the Quebec personal
    credit, so provincial tax lands on the first dollar for every member alike.
    That direction never under-taxes a withdrawal, and it is declared in
    RESP_MODEL_APPROXIMATIONS rather than hidden."""
    results = _run(_one_child_config(child_income=0.0))
    study = _study_years(results)
    assert len(study) == 4
    assert all(r.resp_eap_tax == pytest.approx(
        resp_eap_tax_on_payment(r.resp_eap_paid, 1.0, 0.0,
                                tax_year=START_YEAR, province=PROVINCE))
        for r in study)
    assert sum(r.resp_eap_paid for r in study) > 0
    assert study[-1].resp_balance < 1.0, "the plan still winds down"

    working = _run(_one_child_config(child_income=60_000))
    assert (sum(r.resp_eap_tax for r in working)
            > sum(r.resp_eap_tax for r in study))


def test_a_collapsed_plan_is_still_priced_by_the_aip_path_not_the_eap_one():
    """DP#17, the other side of the decision: no EAP is paid, so no EAP tax is
    charged -- the AIP path prices the collapse (#568/#578), at the
    SUBSCRIBER's rate plus the 20% penalty, and keeps doing so."""
    cfg = _one_child_config(child_income=45_000)
    cfg['accounts']['resp_used_for_education'] = False
    cfg['assumptions']['resp_used_for_education'] = False
    results = _run(cfg)

    assert all(r.resp_eap_tax == 0 for r in results)
    assert all(r.resp_eap_paid == 0 for r in results)
    assert results[0].resp_aip_tax > 0


# ============================================================================
# End to end, from the CONTRACT: a child's `people[].incomes[]` reaches the
# beneficiary's marginal rate. This is the surface the issue measured ("a child
# from $6,000 to $60,000 leaves terminal assets identical"), driven through
# ``input_contract.load_and_map`` so the adapter, the mapping and the fold are
# all in the path -- a leaf being read by the adapter is not the same as the
# block reaching the engine (AGENTS.md).
# ============================================================================

def _run_document(doc: dict, tmp_path):
    import json
    import input_contract

    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    return FamilySimulation(
        config, adapter=CanadaAdapter(config)).run()


def test_a_childs_declared_contract_income_prices_its_eap(tmp_path):
    import copy
    import json
    from pathlib import Path

    example = (Path(__file__).resolve().parent.parent / 'examples'
               / 'lifedraft' / 'minimal-two-adult' / 'input.json')
    doc = json.loads(example.read_text())
    beneficiary = next(p for p in doc['people'] if p['id'] == 'ca')

    baseline = _run_document(copy.deepcopy(doc), tmp_path)
    paid = [r for r in baseline if r.resp_eap_paid > 0]
    assert paid, ("the shipped example must actually pay an EAP, or this test "
                  "proves nothing about who is taxed")

    working = copy.deepcopy(doc)
    for person in working['people']:
        if person['id'] == beneficiary['id']:
            person['incomes'] = [
                {'id': 'ca_employment', 'kind': 'employment', 'amount': 60_000,
                 'from': '2015-01-01', 'to': None}]
    with_income = _run_document(working, tmp_path)

    assert (sum(r.resp_eap_tax for r in with_income)
            > sum(r.resp_eap_tax for r in baseline)), (
        "the beneficiary's declared contract income did not raise the tax on "
        "its own EAP -- the EAP is still priced without the person who owes it")
    assert with_income[-1].total_assets != baseline[-1].total_assets


# ============================================================================
# The golden invariant: it moves, and by the amount this fix charges.
# ============================================================================

def test_the_golden_households_study_years_pay_eap_tax():
    """The shipped 46-year household pays 43.5k of EAP; before #894 no year was
    charged anything. Its beneficiaries declare no income, so the figure is the
    province's tax on the first dollar (the projection's seam applies the
    federal credits and not the Quebec personal credit), charged on the whole
    EAP because the payment is by definition the grants plus the earnings."""
    from test_golden_trajectory_581 import golden_household_config, _run as golden_run

    results = golden_run(golden_household_config())
    charged = [r for r in results if r.resp_eap_tax > 0]
    assert charged, "the golden household's EAP is untaxed again"
    assert all(r.resp_eap_paid > 0 for r in charged)
    assert sum(r.resp_eap_tax for r in results) == pytest.approx(
        6_094.183380058152)
    # The invariant moved by LESS than the tax compounded, because part of the
    # charge displaces non-registered dollars rather than registered ones --
    # measured, not predicted (AGENTS.md carries the before/after sentence).
    assert results[-1].total_assets == pytest.approx(11_560_109.37419815)


# ============================================================================
# "Is the beneficiary still a non-taxpayer somewhere?" Measured, because a
# forced-to-zero income would make the EAP tax zero whatever fraction is
# declared, and `resp_eap_tax` alone would not fix that.
# ============================================================================

def test_the_eap_tax_crosses_a_bracket_as_the_beneficiary_income_rises():
    """The EAP is priced at the bracket it LANDS in, so a beneficiary income
    that pushes part of the payment over a bracket boundary pays more.

    Straddle chosen from the data, not hardcoded: 2026 Quebec's first combined
    boundary is $54,345, so $45,000 + $8,000 of EAP stays inside it and
    $50,000 + $8,000 crosses it."""
    brackets = _brackets()
    boundary, first, second = brackets[0]['max'], brackets[0]['rate'], brackets[1]['rate']

    inside = resp_eap_tax_on_payment(
        8_000, 1.0, 45_000, tax_year=START_YEAR, province=PROVINCE)
    crossing = resp_eap_tax_on_payment(
        8_000, 1.0, 50_000, tax_year=START_YEAR, province=PROVINCE)

    assert 45_000 + 8_000 < boundary < 50_000 + 8_000, (
        "the fixture no longer straddles a bracket -- pick new round numbers")
    assert inside == pytest.approx(8_000 * first)
    assert crossing == pytest.approx(
        (boundary - 50_000) * first + (58_000 - boundary) * second)
    assert crossing > inside


def test_the_fold_charges_more_when_the_beneficiary_crosses_the_bracket():
    """The same straddle through the ENGINE: two contracts identical except the
    beneficiary's declared income, one on each side of a bracket."""
    inside = _run(_one_child_config(child_income=45_000))
    crossing = _run(_one_child_config(child_income=50_000))

    first_inside = _study_years(inside)[0]
    first_crossing = _study_years(crossing)[0]
    assert first_inside.resp_eap_paid == pytest.approx(first_crossing.resp_eap_paid)
    assert first_crossing.resp_eap_tax > first_inside.resp_eap_tax
    assert (sum(r.resp_eap_tax for r in crossing)
            > sum(r.resp_eap_tax for r in inside))


def test_a_beneficiary_salary_that_starts_later_is_refused_not_silently_zeroed(tmp_path):
    """The one way a child's income could be FORCED to zero is a salary that is
    not yet in effect: the child seam keeps only today's scalar (#698), so a
    future-dated employment income trips the adult-compute boundary and is
    REFUSED. It must stay that way -- if it were accepted, `gross_income` would
    be 0.0 and the EAP would be priced as if the student never worked, which is
    the under-taxation direction #894 exists to remove."""
    import copy
    import json
    from pathlib import Path

    from contract_errors import ContractAdaptationError

    example = (Path(__file__).resolve().parent.parent / 'examples'
               / 'lifedraft' / 'minimal-two-adult' / 'input.json')
    doc = json.loads(example.read_text())
    as_of = doc['as_of']
    future = copy.deepcopy(doc)
    for person in future['people']:
        if person['id'] == 'ca':
            start = str(int(as_of[:4]) + 1) + '-06-01'
            person['incomes'] = [
                {'id': 'ca_employment', 'kind': 'employment', 'amount': 40_000,
                 'from': start, 'to': None}]

    with pytest.raises(ContractAdaptationError):
        _run_document(future, tmp_path)


# ===========================================================================
# Both halves of the round trip refuse the same terms, and the objective's
# assumptions block EMITS them (issue #894 review threads 1 and 2).
# ===========================================================================

def test_export_refuses_the_terms_the_loader_refuses(tmp_path):
    """Thread 1: `config_to_dict` writes both EAP terms verbatim, so exporting a
    config the LOADER refuses would emit a document this module cannot read
    back -- DP#24's "exact inverses" would be false, and the household would hold
    a saved file that cannot be loaded.

    Same shape as `_refuse_margin_without_facility` (#99): a state
    `from_dict` cannot produce (only `dataclasses.replace`/attribute assignment
    can) is refused on the way OUT too."""
    import dataclasses

    good = SimulationConfig.from_dict({})
    exported = good.to_dict()['assumptions']
    # The round trip is exact for the statutory state.
    assert exported['resp_eap_taxable_portion'] == 1.0
    assert exported['resp_lump_sum_eap_tax_rate'] == good.resp_lump_sum_eap_tax_rate

    for broken in ({'resp_eap_taxable_portion': 0.6},
                   {'resp_lump_sum_eap_tax_rate': 0.05}):
        config = dataclasses.replace(good, **broken)
        with pytest.raises(ValueError, match='RC4092'):
            config.to_dict()
        # ... and the document never reaches the disk.
        path = tmp_path / 'saved.json'
        with pytest.raises(ValueError):
            path.write_text(__import__('json').dumps(config.to_dict()))
        assert not path.exists()


def test_objective_cfg_emits_both_eap_terms_with_their_renamed_names():
    """Thread 2: the trajectory invariant no-ops when these keys are absent, so
    a rename that ORPHANED them would silently disable a real check. Pin the
    emission here, where the rename would land."""
    import objective

    config = SimulationConfig.from_dict({})
    assumptions = objective.objective_cfg(config)['assumptions']
    assert assumptions['resp_eap_taxable_portion'] == config.resp_eap_taxable_portion
    assert (assumptions['resp_lump_sum_eap_tax_rate']
            == config.resp_lump_sum_eap_tax_rate)
    # The pre-rename spelling is gone from the emitted block.
    assert 'resp_eap_tax_rate' not in assumptions


def test_the_estate_invariant_NAMES_its_skip_when_it_cannot_price_the_resp():
    """Thread 2, mechanism half: the check cannot price a terminal RESP without
    both terms, so it skips -- but an unnamed skip is indistinguishable from a
    pass (the "a check that cannot fail" defect). The skip is announced, naming
    the check and the keys that were missing."""
    from trajectory_invariants import run_invariant
    from year_result import YearResult

    rows = [YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                       non_reg_acb=0.0)]
    ctx = {'house_value': 0.0, 'start_year': START_YEAR,
           # Issue #896: the province and the estate plan are pricing inputs,
           # not defaults.
           'tax_province': 'quebec', 'estate': {}}

    with pytest.warns(UserWarning, match='skipped') as caught:
        assert run_invariant(
            'estate_value_never_exceeds_pretax_balance_sheet', rows, ctx) == []
    message = str(caught[0].message)
    assert 'estate_value_never_exceeds_pretax_balance_sheet' in message
    assert 'resp_lump_sum_eap_tax_rate' in message
    assert 'objective_cfg' in message, (
        'the skip must name the line that emits the keys in a real run')

    # With the keys, it runs and stays silent: the warning is the SKIP, not a
    # blanket one.
    import warnings as _warnings

    with _warnings.catch_warnings():
        _warnings.simplefilter('error')
        assert run_invariant(
            'estate_value_never_exceeds_pretax_balance_sheet', rows,
            {**ctx, 'assumptions': {'resp_eap_taxable_portion': 1.0,
                                    'resp_lump_sum_eap_tax_rate': 0.15}}) == []


def test_the_schema_pins_the_portion_to_the_law_and_the_loader_refuses_anyway():
    """Issue #894 review: the schema and the load-time refusal are BOTH
    load-bearing, and neither replaces the other.

    The schema's `"const": 1.0` refuses a DOCUMENT at the contract boundary,
    where its author reads the schema. It does not protect a raw
    `SimulationConfig.from_dict({...})` or a `dataclasses.replace(...)`, which
    never pass through validation -- that is what
    `refuse_non_statutory_eap_terms` covers. This test pins both, so a future
    reader cannot delete one believing it is a duplicate."""
    import json
    from pathlib import Path

    from contract_schema import validate_contract
    from contract_errors import ContractValidationError

    schema = json.loads(
        (Path(__file__).resolve().parent.parent / 'schema' / 'countries'
         / 'canada' / 'input_schema.json').read_text())
    leaf = (schema['$defs']['assumptions']['properties']['resp']
            ['properties']['eap_taxable_portion'])
    assert leaf['const'] == 1.0, 'the schema must not describe a value the engine refuses'
    assert 'RC4092' in leaf['description'], 'the schema must carry the law'
    assert 'refuse_non_statutory_eap_terms' in leaf['description'], (
        'the schema must say the load-time refusal exists beside it')

    # The schema refuses a 0.6 document at the contract boundary ...
    doc = json.loads(
        (Path(__file__).resolve().parent.parent / 'examples' / 'lifedraft'
         / 'minimal-two-adult' / 'input.json').read_text())
    validate_contract(doc)  # the shipped example is valid
    doc['assumptions']['resp']['eap_taxable_portion'] = 0.6
    with pytest.raises(ContractValidationError):
        validate_contract(doc)

    # ... and the loader refuses a dict that never met the schema.
    with pytest.raises(ValueError, match='the law taxes the WHOLE EAP'):
        SimulationConfig.from_dict(
            {'assumptions': {'resp_eap_taxable_portion': 0.6}})


def test_run_path_ctx_carries_exactly_the_objectives_assumptions_block():
    """Issue #894 review, the structural half: `run_path_ctx` must take the
    emitter's block, not re-list keys.

    It re-listed two of the three keys and dropped `capital_gains_inclusion`,
    which `objective.py:331` then read at its 0.50 default -- so the
    after-tax-estate check priced a terminal unrealized gain at the DEFAULT
    rate instead of the contract's. That is a wrong price, not a style nit, and
    a hand-copied list drifts again on the next key.

    The assertion compares the WHOLE block's keys and values against the
    emitter's, so it catches an omission instead of freezing one."""
    import dataclasses

    import objective
    from trajectory_invariants import run_path_ctx

    config = dataclasses.replace(
        SimulationConfig.from_dict(_one_child_config(child_income=45_000)),
        capital_gains_inclusion=0.6667)

    emitted = objective.objective_cfg(config)['assumptions']
    carried = run_path_ctx(config)['assumptions']
    assert carried == emitted, (
        'run_path_ctx must carry the objective\'s assumptions block verbatim')
    assert carried['capital_gains_inclusion'] == 0.6667
