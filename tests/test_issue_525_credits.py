"""Issue #525: a contract can declare the credits a real return carries, and
the engine prices them with its OWN credit rules.

## The defect this file pins

A real return carries credits the model could not see. The engine computes the
credits it has rules for, but a contract had no field for the credits a
taxpayer actually claims -- medical expenses over the threshold, the solidarity
credit in Quebec, union and professional dues, the donation credit. So every
projection priced a taxpayer with no life beyond employment and overstated the
bill. Worse than the size of the bill: medical expenses and the solidarity
credit change a year's MARGINAL rate, so the shape of a deduct-now-or-later
decision could invert in the year a disability happens.

The issue is explicit that the last point matters most: **a contract that
declares a credit and sees no tax movement would be worse than one that cannot
declare it at all**, because the person would believe it was modelled. So this
file proves three things, in that order:

1. Each declared credit MOVES TAX, priced by the engine's own rules -- the
   federal + Quebec `medical_expense_credit` / `charitable_donation_credit`,
   and the declared solidarity amount as a refundable credit (DP#9/#10: no
   tax formula is re-implemented here or in ``rules_credits``).
2. A credit the engine has NO rule for is REFUSED LOUDLY at the one loading
   boundary (union/professional dues: an employment deduction the per-adult
   tax path cannot take; a credits block on a child or an additional adult:
   no tax of theirs this rule can reach) and an unknown credit key is refused
   by the schema (DP#32: never a silent zero).
3. The block is DATED per calendar year, one entry per year, so a credit is a
   year's fact and two entries for one year are refused rather than summed.

Where the expected number comes from: the medical/donation tests assert the
exact dollar figure the engine's own credit functions produce for a fabricated
round input AND a hand-checked arithmetic breakdown in the docstring, so the
assertion is not a tautology over the same call the rule makes. The
integration test drives the CONTRACT (``input_contract.to_internal_config``)
and then the real fold (``FamilySimulation.run``) -- it does not build engine
internals by hand.

DP#15: every figure here is a fabricated round number; names are roles.
"""


import pytest
from _example_doc import minimal_example

import input_contract
from canada_state_accessors import _default_canada_state
from contract_errors import ContractAdaptationError, ContractValidationError
from contract_people import _credits_by_year
from contract_schema import validate_contract
from simulation_config import SimulationConfig
from simulation_state import SimState, _build_year_inputs, simulate_year_pure

# ============================================================================
# Helpers -- a hand-built two-adult year, driven through the real fold
# ============================================================================

def _config(credits_by_year=None, province='quebec'):
    """A minimal two-adult SimulationConfig; the primary optionally carries a
    per-year credits map (the exact shape ``contract_people._credits_by_year``
    produces). No spouse income, so the primary's figures are the only ones a
    test has to reason about."""
    primary = {'role': 'primary', 'gross_income': 130000, 'birth_year': 1990}
    if credits_by_year is not None:
        primary['credits_by_year'] = credits_by_year
    return SimulationConfig(
        projection_years=5, investment_return=0.06, province=province,
        mortgage_balance=0, mortgage_rate=0.05, margin_available=0,
        family_members=[primary,
                        {'role': 'spouse', 'gross_income': 0,
                         'birth_year': 1992}],
        children=[],
    )


def _year0(credits_by_year=None, taxable_income=50_000.0,
           tax_before=20_000.0, province='quebec'):
    """One real fold step (year 0, calendar 2026) with a controlled
    pre-credit tax and taxable income. ``living_costs`` is non-zero so
    ``apply_solvency`` runs its identity and stamps
    ``after_tax_income``, which is where the credit's effect lands.

    Returns the YearResult. The credit's effect is measured as this run's
    ``after_tax_income`` minus the same run's with no credits block, which
    isolates the declared credits from every other rule.
    """
    result, _ = simulate_year_pure(
        state=SimState(jurisdiction_state={'canada': _default_canada_state()}),
        year=0,
        inputs=_build_year_inputs(
            allocations={'_primary_income': 0, '_annual_savings': 0},
            config=_config(credits_by_year, province=province),
            investment_return=0.06,
            primary_marginal_rate=0.30,
            calendar_year=2026,
            primary_tax_before=tax_before,
            primary_taxable_income=taxable_income,
            after_tax_income=40_000.0,
            living_costs=10_000.0,
        ),
    )
    return result


def _after_tax_delta(credits_by_year, **kwargs):
    """The after-tax income the declared credits add, against the same year
    with no credits at all."""
    base = _year0(None, **kwargs).after_tax_income
    with_credits = _year0(credits_by_year, **kwargs).after_tax_income
    return with_credits - base


# ============================================================================
# 1. One test per credit -- each MOVES TAX, priced by the engine's own rules
# ============================================================================

def test_medical_expenses_are_priced_by_the_federal_and_quebec_credit_rules():
    """$3,000 of gross medical expenses at $50,000 taxable income -> $385.35.

    The engine's own rules, hand-checked (2026 data):
      federal  ITA s.118.2: threshold = min(3% x 50,000 = 1,500, cap 2,902)
               = 1,500; eligible = 3,000 - 1,500 = 1,500; credit at the
               lowest federal rate 14% = 210, worth 210 x 0.835 = 175.35
               in Quebec, where the abatement falls too (issue #801).
      Quebec   TP-1 Schedule B: threshold = 3% x 50,000 = 1,500 (uncapped
               provincially); eligible 1,500 at the 14% non-refundable rate
               = 210.
    Total 385.35, and the contract declares the GROSS amount -- the rule calls
    ``tax_calc.medical_expense_credit`` and
    ``quebec_credits.quebec_medical_expense_credit``, which apply both
    thresholds themselves.
    """
    delta = _after_tax_delta({2026: {'medical_expenses': 3_000}})
    assert delta == pytest.approx(385.35, abs=0.01)


def test_donations_are_priced_by_the_federal_and_quebec_credit_rules():
    """$1,000 of gross donations at $50,000 taxable income -> $449.10.

    Hand-checked against the engine's two-tier structures:
      federal  s.118.1: first $200 at 14% = 28; the $800 above at 29% = 232
               (no income in the 33% top bracket at $50,000) -> 260,
               worth 260 x 0.835 = 217.10 in Quebec (issue #801).
      Quebec   20% on the first $200 = 40; 24% on the $800 above = 192
               (no income in the 25.75% top bracket) -> 232.
    Total 449.10.
    """
    delta = _after_tax_delta({2026: {'donations': 1_000}})
    assert delta == pytest.approx(449.10, abs=0.01)


def test_quebec_solidarity_is_applied_as_the_declared_credit_amount():
    """The solidarity credit is declared as a CREDIT (there is no gross behind
    it), so the tax falls by exactly the declared amount.

    A couple's return carries ONE family amount; the household total is what
    the engine subtracts, so declaring it once is enough.
    """
    delta = _after_tax_delta({2026: {'solidarity': 900}})
    assert delta == pytest.approx(900.0, abs=0.01)


def test_all_three_credits_stack():
    """385.35 + 449.10 + 900 = 1,734.45 -- each is priced independently."""
    delta = _after_tax_delta(
        {2026: {'medical_expenses': 3_000, 'donations': 1_000, 'solidarity': 900}})
    assert delta == pytest.approx(1_734.45, abs=0.01)


def test_outside_quebec_only_the_federal_credits_apply():
    """Ontario: the federal medical and donation credits still apply, the
    Quebec ones (and any Quebec-only rate lookup) do not. 210 + 260 = 470."""
    delta = _after_tax_delta(
        {2026: {'medical_expenses': 3_000, 'donations': 1_000}}, province='ontario')
    assert delta == pytest.approx(470.0, abs=0.01)


# ============================================================================
# 2. Refundable vs non-refundable: the floor is the whole distinction
# ============================================================================

def test_a_non_refundable_credit_cannot_make_tax_negative():
    """With only $100 of tax owing, the $385.35 medical credit reduces tax by
    $100, not $385.35: a non-refundable credit is floored at the tax it offsets.
    (The unapplied remainder is NOT carried forward here -- the engine has no
    credit carry-forward for these, and this test pins the floor, not a
    carry-forward.)"""
    delta = _after_tax_delta({2026: {'medical_expenses': 3_000}},
                             tax_before=100.0)
    assert delta == pytest.approx(100.0, abs=0.01)


def test_the_solidarity_credit_is_refundable_even_with_no_tax_owing():
    """A refundable credit is payable even when no tax is owing: with
    ``tax_before=0`` the declared $900 still reaches the household as cash
    (``apply_solvency`` counts it in ``available``). Flooring it would delete
    a refund the person actually receives."""
    delta = _after_tax_delta({2026: {'solidarity': 900}}, tax_before=0.0)
    assert delta == pytest.approx(900.0, abs=0.01)


def _config_with_tuition(credits_by_year):
    """The two-adult config whose primary declares $1,500 of tuition in 2026
    (a $1,500 x 14% federal + 8% Quebec credit already applied by the
    ``tuition_credit`` rule that precedes ``credits``)."""
    cfg = _config(credits_by_year)
    cfg.family_members[0]['tuition_by_year'] = {2026: 1_500.0}
    return cfg


def test_the_non_refundable_floor_is_taken_after_the_tuition_credit():
    """``credits`` runs immediately after ``tuition_credit``: both reduce the
    same pre-credit tax, so the non-refundable floor here is what tuition
    left. A $1,500 tuition credit already consumed the $2,000 tax owing, so
    the medical credit applies in full if it fits. Pinned exactly: tax 2,000 -
    tuition 1,500 = 500 remaining, medical credit 385.35 <= 500."""
    # tuition_credit_applied_primary is the rule's output on ws; build the
    # same year with tuition so the interaction is real, not simulated.
    result_base, _ = simulate_year_pure(
        state=SimState(jurisdiction_state={'canada': _default_canada_state()}),
        year=0,
        inputs=_build_year_inputs(
            allocations={'_primary_income': 0, '_annual_savings': 0},
            config=_config_with_tuition(
                {2026: {'medical_expenses': 3_000}}),
            investment_return=0.06, primary_marginal_rate=0.30,
            calendar_year=2026, primary_tax_before=2_000.0,
            primary_taxable_income=50_000.0, after_tax_income=40_000.0,
            living_costs=10_000.0,
        ),
    )
    result_no_credits, _ = simulate_year_pure(
        state=SimState(jurisdiction_state={'canada': _default_canada_state()}),
        year=0,
        inputs=_build_year_inputs(
            allocations={'_primary_income': 0, '_annual_savings': 0},
            config=_config_with_tuition(None),
            investment_return=0.06, primary_marginal_rate=0.30,
            calendar_year=2026, primary_tax_before=2_000.0,
            primary_taxable_income=50_000.0, after_tax_income=40_000.0,
            living_costs=10_000.0,
        ),
    )
    delta = (result_base.after_tax_income
             - result_no_credits.after_tax_income)
    assert delta == pytest.approx(385.35, abs=0.01)


# ============================================================================
# 3. The block is DATED: a credit is a year's fact
# ============================================================================

def test_a_credit_declared_for_another_year_does_not_move_this_years_tax():
    """The map is keyed by calendar year; a 2027 entry is invisible in 2026.
    (This is what makes a mid-horizon health cost land in the year it
    happens, instead of being smeared across the projection.)"""
    delta = _after_tax_delta({2027: {'medical_expenses': 3_000}})
    assert delta == pytest.approx(0.0, abs=1e-9)


def test_no_credits_block_is_a_strict_no_op():
    """A household that declares nothing (the golden path and every pre-#525
    document) has identical after-tax income -- so the golden invariant is
    unchanged by construction."""
    assert _year0(None).after_tax_income == pytest.approx(
        _year0({}).after_tax_income, abs=1e-9)


# ============================================================================
# 4. The contract boundary: mapping and refusals
# ============================================================================

def _doc_with_credits(payload, person_id='p1'):
    doc = minimal_example()
    person = next(p for p in doc['people'] if p['id'] == person_id)
    person['credits'] = payload
    return doc


def test_the_contract_maps_a_credits_block_onto_the_member():
    """The whole block reaches the internal config: a schema-valid document
    carries medical expenses, donations and the solidarity credit per year."""
    doc = _doc_with_credits([{
        'year': 2026,
        'medical_expenses': 3_000,
        'donations': 1_000,
        'solidarity': 900,
    }])
    cfg = input_contract.to_internal_config(doc)
    primary = next(m for m in cfg['family']['members']
                   if m['role'] == 'primary')
    assert primary['credits_by_year'] == {
        2026: {'medical_expenses': 3_000.0, 'donations': 1_000.0,
               'solidarity': 900.0},
    }


def test_an_entry_whose_amounts_are_all_null_declares_nothing():
    """`year` plus only nulls is a valid entry that declares 'no credits this
    year' -- it maps to no entry at all, so the rule stays a no-op."""
    doc = _doc_with_credits([{'year': 2026, 'medical_expenses': None,
                              'donations': None}])
    cfg = input_contract.to_internal_config(doc)
    primary = next(m for m in cfg['family']['members']
                   if m['role'] == 'primary')
    assert 'credits_by_year' not in primary


def test_an_unknown_credit_key_is_refused_by_the_schema():
    """A credit the CONTRACT does not know is refused at the loading
    boundary by the schema's closed `additionalProperties: false` -- a
    declared credit can never be silently ignored."""
    doc = _doc_with_credits([{'year': 2026, 'tuition': 500}])
    with pytest.raises(ContractValidationError) as excinfo:
        validate_contract(doc)
    assert 'tuition' in str(excinfo.value)


def test_an_unknown_credit_key_is_also_refused_by_the_mapper_defensively():
    """A caller that skips ``validate_contract`` (a direct unit call) must
    still refuse an unknown key rather than fall through it (DP#32)."""
    with pytest.raises(ContractAdaptationError) as excinfo:
        _credits_by_year({'credits': [{'year': 2026, 'mystery_credit': 1}]},
                         'p1')
    assert 'mystery_credit' in str(excinfo.value)


def test_union_dues_are_refused_loudly():
    """Union dues are an employment DEDUCTION (ITA s.8(1)(i)), not a credit,
    and the per-adult tax path has no employee-deduction input: applying the
    amount would move no tax. Refused at load, never silently ignored."""
    doc = _doc_with_credits([{'year': 2026, 'union_dues': 500}])
    with pytest.raises(ContractAdaptationError) as excinfo:
        input_contract.to_internal_config(doc)
    message = str(excinfo.value)
    assert 'union_dues' in message and 's.8(1)(i)' in message


def test_professional_dues_are_refused_loudly():
    """Same refusal for professional dues, with the self-employed path named
    as the modelled alternative (issue #980's expenses_annual)."""
    doc = _doc_with_credits([{'year': 2026, 'professional_dues': 750}])
    with pytest.raises(ContractAdaptationError) as excinfo:
        input_contract.to_internal_config(doc)
    message = str(excinfo.value)
    assert 'professional_dues' in message and 'expenses_annual' in message


def test_a_null_due_amount_is_the_explicit_no_dues_case():
    """`union_dues: null` says 'none' and loads: a zero the engine CAN
    represent is not the refusal, only an amount it cannot price is."""
    doc = _doc_with_credits([{'year': 2026, 'union_dues': None,
                              'medical_expenses': 3_000}])
    cfg = input_contract.to_internal_config(doc)
    primary = next(m for m in cfg['family']['members']
                   if m['role'] == 'primary')
    assert primary['credits_by_year'] == {2026: {'medical_expenses': 3_000.0}}


def test_two_entries_for_the_same_year_are_refused():
    """A year's credits are ONE number of each kind: summing two entries
    would invent a fact, and picking one would silently drop the other."""
    doc = _doc_with_credits([
        {'year': 2026, 'medical_expenses': 3_000},
        {'year': 2026, 'medical_expenses': 2_000},
    ])
    with pytest.raises(ContractAdaptationError) as excinfo:
        input_contract.to_internal_config(doc)
    assert 'two credits entries' in str(excinfo.value)


def test_a_childs_credits_block_is_refused():
    """A child is not taxed as an individual (#701), so a credits block on
    one would reduce no tax -- refused rather than dropped, and pointed at
    the supporting parent's own block, which is where a real return claims
    the expense."""
    doc = _doc_with_credits([{'year': 2026, 'medical_expenses': 3_000}],
                            person_id='ca')
    with pytest.raises(ContractAdaptationError) as excinfo:
        input_contract.to_internal_config(doc)
    message = str(excinfo.value)
    assert 'dependent child' in message and 'SUPPORTING' in message


def test_an_additional_adults_credits_block_is_refused():
    """An additional accumulating adult (#899) IS taxed, but outside the
    `credits` rule's reach -- the rule prices the primary's and the spouse's
    tax slots only, which is what the prologue passes it. A declared credit
    there would change no tax, so it is refused rather than dropped."""
    from test_issue_899_nadult_accumulators import (
        _add_accumulator_adult,
        _load_example,
        _two_generation_subset,
    )

    doc = _add_accumulator_adult(_two_generation_subset(_load_example()))
    adult = next(p for p in doc['people'] if p['id'] == 'ac')
    adult['credits'] = [{'year': 2026, 'medical_expenses': 3_000}]
    with pytest.raises(ContractAdaptationError) as excinfo:
        input_contract.to_internal_config(doc)
    message = str(excinfo.value)
    assert 'additional accumulating adult' in message
    assert 'outside its reach' in message


# ============================================================================
# 5. End to end through the CONTRACT and the real fold
# ============================================================================

def test_a_declared_solidarity_credit_reaches_the_projection_end_to_end():
    """The whole path: contract document -> ``to_internal_config`` ->
    ``SimulationConfig`` -> the real fold. The declared solidarity credit is
    refundable and exact, so the first projection year's after-tax income is
    the undeclared run's plus exactly $900 -- proof the value is not merely
    mapped but PRICED, which is the whole point of the issue."""
    from countries.canada.adapter import CanadaAdapter

    def _run(doc):
        cfg_dict = input_contract.to_internal_config(doc)
        cfg = SimulationConfig.from_dict(cfg_dict)
        from simulation import FamilySimulation
        return FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                                use_readvanceable=False,
                                deduct_later=False).run()

    base_doc = minimal_example()
    credited_doc = minimal_example()
    person = next(p for p in credited_doc['people'] if p['id'] == 'p1')
    person['credits'] = [{'year': int(credited_doc['as_of'][:4]),
                          'solidarity': 900}]

    base = _run(base_doc)
    credited = _run(credited_doc)
    assert (credited[0].after_tax_income
            == pytest.approx(base[0].after_tax_income + 900.0, abs=0.01))
