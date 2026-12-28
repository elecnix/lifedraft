#!/usr/bin/env python3
"""Issue #896: the walk between a run-path context and the checks that read it.

``trajectory_invariants`` has two halves that must agree, and nothing made them:

  - ``run_path_ctx(config)`` builds the ``ctx`` that ``assert_run_invariants``
    hands to every check on EVERY production run;
  - each check names the ``ctx`` keys it reads, in Python, with no registry.

A key a check reads but the context never provides is a check that cannot
price what it is checking -- and the gap is invisible, because a ``ctx.get``
with a default turns "nobody supplied this" into "a plausible number".
That is exactly what happened to
``estate_value_never_exceeds_pretax_balance_sheet``: it prices the
deemed-disposition tax at death, read ``ctx.get('tax_province', 'quebec')``,
and NOTHING in production ever wrote ``tax_province`` -- so had it been
registered it would have priced every household, Ontario or not, at the
Quebec barème. And it was not registered either: ``RUN_PATH_INVARIANTS``
carried five names, not its own, so on a real run the check did not even get
as far as the wrong province.

This module is the fix in three parts, and the third is the one that stops the
fourth defect:

  1. **the walk, in both directions** (``TestTheWalk``):
     every ``ctx`` key a REGISTERED invariant reads has a known provider, and
     that is a FAILURE when one does not; every key the production context
     provides is read by something, or is on the intentionally-carried list,
     and that is a WARNING in the test output when one is not. One direction
     is a hard gate, the other is a slow leak detector -- a context that
     accumulates keys nobody reads is the same defect arriving more slowly.
  2. **the registration** (``TestRegistration``): the estate check is in
     ``RUN_PATH_INVARIANTS``, so a sixth decorator is not decoration.
  3. **the province has no default** (``TestTheProvinceHasNoDefault``): a
     check that prices a household at a province its contract does not
     declare is worse than an absent check, because it answers confidently.
     Either the context provides it from the contract, or the check REFUSES
     with a message naming what is missing.

The walk is static (AST) on purpose: it reads the source of
``trajectory_invariants``, so a check that is never called by a test is still
audited. It is also STRICT about what it cannot read -- an unrecognised use of
``ctx`` (``ctx.items()``, ``'k' in ctx``, a hand-off to a function outside the
module) makes the audit FAIL rather than quietly see one key fewer. A walk
that silently under-reports is #896 wearing the auditor's badge.

Fabricated round numbers, role-based names only (DP#4/DP#15).
"""

import ast
import os
import sys
import warnings
from typing import Dict, List, Set

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import trajectory_invariants as ti
from simulation_config import SimulationConfig
from year_result import YearResult

CHECK = 'estate_value_never_exceeds_pretax_balance_sheet'
START_YEAR = 2026

# How many distinct ``ctx`` keys the walk must be able to see across the whole
# registry. Not a target to hit -- a floor that catches a walk which stopped
# seeing keys at all (a renamed ``ctx`` parameter, a refactor to ``**kwargs``),
# because "no key is missing a provider" is trivially true when the walk reads
# no keys (the #896 shape: an empty result that looks like a pass).
MIN_KEYS_SEEN = 20


# ============================================================================
# The walker: ``@invariant`` name -> the ctx keys that check reads.
# ============================================================================

class UnanalysableCtxUse(AssertionError):
    """The walk found a use of ``ctx`` it cannot interpret.

    Deliberately not a silent skip: under-reporting the keys a check reads is
    how this audit would certify a check it cannot see, which is the defect it
    exists to catch (DP#32).
    """


def _positional(fn: ast.FunctionDef) -> List[str]:
    return [a.arg for a in fn.args.args]


def _check_ctx_param(fn: ast.FunctionDef) -> str:
    """The parameter a ``@invariant`` check receives its context under.

    By POSITION, not by name: the registry's contract is ``(results, ctx)``, so
    the context is the second positional parameter whatever it is called.
    Guessing the name and falling back to ``names[1]`` is how the walk would
    mis-read a helper (Cite review: a callee's context is its FIRST positional
    parameter, which need not be called ``ctx`` either).
    """
    names = _positional(fn)
    if len(names) < 2:
        raise UnanalysableCtxUse(
            f'{fn.name} takes fewer than two parameters, so it cannot be an '
            f'invariant check (results, ctx)')
    return names[1]


def _callee_ctx_param(fn: ast.FunctionDef) -> str:
    """The parameter a module helper receives a handed-over ``ctx`` under: its
    first positional parameter, by position again."""
    names = _positional(fn)
    if not names:
        raise UnanalysableCtxUse(
            f'{fn.name} is called with ctx as its first argument but takes no '
            f'positional parameter')
    return names[0]


def _walk_source(source: str) -> Dict[str, Set[str]]:
    """``@invariant`` name -> ctx keys read, from module SOURCE.

    Follows a hand-off to another function in the same module when ``ctx`` is
    its first argument (``require_start_year(ctx, 'name')`` reads
    ``start_year``, and a check that only reaches a key that way must be
    credited with it). Every other use of ``ctx`` must be one of:

      - ``ctx.get('key')`` / ``ctx.get('key', default)``
      - ``ctx['key']``
      - ``ctx`` as the first positional argument of a function in this module

    Anything else raises ``UnanalysableCtxUse`` with its line number.
    """
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

    def keys_for(fn_name: str, seen: Set[str], call_stack: str,
                 entry: bool = False) -> Set[str]:
        if fn_name in seen:
            return set()
        seen = seen | {fn_name}
        fn = functions[fn_name]
        param = _check_ctx_param(fn) if entry else _callee_ctx_param(fn)
        parents = {child: node for node in ast.walk(fn)
                   for child in ast.iter_child_nodes(node)}

        keys: Set[str] = set()
        handoffs: Set[str] = set()

        def unrecognised(node: ast.AST) -> UnanalysableCtxUse:
            return UnanalysableCtxUse(
                f"{call_stack}: unrecognised use of ctx on line "
                f"{getattr(node, 'lineno', '?')} ({ast.unparse(node)[:60]!r}). "
                f"The ctx audit cannot see the keys a check reads through it, "
                f"and an audit that silently sees fewer keys certifies checks "
                f"it cannot see (#896). Either read the key with ctx.get(...)/"
                f"ctx[...], or extend this walker.")

        for node in ast.walk(fn):
            if not (isinstance(node, ast.Name) and node.id == param):
                continue
            parent = parents.get(node)
            if isinstance(parent, ast.Attribute) and parent.attr == 'get' \
                    and parent.value is node:
                call = parents.get(parent)
                if isinstance(call, ast.Call) and call.func is parent:
                    if call.args and isinstance(call.args[0], ast.Constant) \
                            and isinstance(call.args[0].value, str):
                        keys.add(call.args[0].value)
                        continue
                raise unrecognised(parent)
            if isinstance(parent, ast.Subscript) and parent.value is node:
                if isinstance(parent.slice, ast.Constant) \
                        and isinstance(parent.slice.value, str):
                    keys.add(parent.slice.value)
                    continue
                raise unrecognised(parent)
            if isinstance(parent, ast.Call) and parent.args[:1] == [node]:
                callee = parent.func
                if isinstance(callee, ast.Name) and callee.id in functions:
                    handoffs.add(callee.id)
                    continue
                raise unrecognised(parent)
            raise unrecognised(node)

        for handoff in handoffs:
            keys |= keys_for(handoff, seen, f'{call_stack} -> {handoff}',
                             entry=False)
        return keys

    registered: Dict[str, Set[str]] = {}
    for fn in functions.values():
        for dec in fn.decorator_list:
            if isinstance(dec, ast.Call) and getattr(dec.func, 'id', '') == 'invariant':
                registered[dec.args[0].value] = keys_for(
                    fn.name, set(), dec.args[0].value, entry=True)
    return registered


def _walk_module() -> Dict[str, Set[str]]:
    """The walk over the real module, keyed exactly as the registry is."""
    with open(ti.__file__, encoding='utf-8') as handle:
        walked = _walk_source(handle.read())
    assert set(walked) == set(ti.all_invariant_names()), (
        'the walk and the runtime registry disagree about which invariants '
        'exist -- a decorator form the walker cannot read, or an invariant '
        'registered somewhere other than trajectory_invariants.py. The walk '
        'would certify a check it never saw.')
    return walked


# ============================================================================
# The provider map: the two halves, read from the code, not restated by hand.
# ============================================================================

def _production_ctx_keys() -> Set[str]:
    """The keys ``run_path_ctx`` provides on every production run.

    Read by CALLING it on several configs rather than by parsing the dict
    literal, and required to be the SAME set for each: a context whose shape
    depends on the config makes ``assert_run_invariants`` check a different
    thing per household, which is how a key ends up provided for one scenario
    and missing for another.
    """
    configs = [
        SimulationConfig(),
        SimulationConfig.from_dict({}),
        SimulationConfig(house_value=800_000.0, mortgage_balance=400_000.0,
                         start_year=START_YEAR),
        SimulationConfig(house_value=800_000.0, start_year=2031),
        SimulationConfig.from_dict({'tax': {'province': 'ontario'}}),
    ]
    key_sets = [frozenset(ti.run_path_ctx(cfg)) for cfg in configs]
    assert len(set(key_sets)) == 1, (
        'run_path_ctx returns a different KEY SET depending on the config: '
        f'{[sorted(s) for s in key_sets]}. The run-path context must have one '
        'shape; a key that appears for some households is a check that no-ops '
        'silently on the others (#896).')
    return set(key_sets[0])


# Keys a registered invariant may read that the PRODUCTION context neither
# provides nor should provide, each with the reason it is the caller's to
# supply. Every entry here is a key whose value is not a fact about one
# household that a config could hand over: it is either a per-check knob or an
# expectation the caller computes INDEPENDENTLY of the code under test (a
# check that reads its own expectation back off that code cannot catch a bug
# both branches share -- #257/#619).
CALLER_SUPPLIED: Dict[str, str] = {
    'expected_year0_new_debt': 'the caller-computed expectation (#257/#619)',
    'opening_heloc_balance': 'a pre-seeded drawn HELOC; SimState opens at 0.0',
    'gross_return': 'the scenario return, derived by the caller',
    'sm_investment_balances': 'derived per year by the caller (no YearResult field)',
    'primary_birth_year': 'declared per scenario, not in the run-path ctx yet',
    'spouse_birth_year': 'declared per scenario, not in the run-path ctx yet',
    'children_birth_years': 'declared per scenario, not in the run-path ctx yet',
    'max_flat_years': 'knob for acb_not_pinned_to_fmv',
    'resp_near_zero_threshold': 'knob for resp_winds_down_after_children_age_out',
    'study_end_age': 'knob for resp_winds_down_after_children_age_out',
    'expect_ruin': 'opt-in: the caller ASSERTING the trajectory should be ruined',
    'margin_never_drawn': 'opt-in: the caller ASSERTING no HELOC was ever drawn',
}

# The one class of key that is neither a fact about the household nor an
# expectation: a KNOB whose default belongs to the check. These may be read by
# a run-path invariant, because they cannot change WHICH number the check
# prices -- only how close is close enough. A fact, a table selector or a year
# never belongs here: that is exactly the set that must come from the run path
# (#896).
PER_CHECK_KNOBS: Dict[str, str] = {
    'tolerance': 'how close is close enough; the default belongs to the check',
}

# Keys the production context carries ON PURPOSE without any invariant reading
# them. Empty today: every key run_path_ctx provides is read (see
# TestTheWalk.test_every_provided_key_is_read_or_declared), and the list is
# here so that adding an unread key is a DECLARED act rather than a warning
# nobody sees twice. An entry that later becomes read must be deleted -- the
# test enforces that, because a stale exemption is a hiding place.
INTENTIONALLY_CARRIED: Dict[str, str] = {}


# ============================================================================
# 1. The walk, in both directions.
# ============================================================================

class TestTheWalk:
    def test_every_ctx_key_a_registered_invariant_reads_has_a_provider(self):
        """Direction one, over EVERY registered check: a key with no provider
        is a check that cannot price what it is checking.

        This is the failing half. On the pre-fix code the estate check read
        ``tax_province``, which no provider wrote -- and nothing noticed,
        because the key had a ``'quebec'`` default. A missing provider must be
        a test failure, not a default.
        """
        walked = _walk_module()
        providers = _production_ctx_keys() | set(CALLER_SUPPLIED) | set(PER_CHECK_KNOBS)
        orphans = sorted(
            (name, key) for name, keys in walked.items() for key in keys
            if key not in providers)
        assert not orphans, (
            'these invariants read a ctx key that NO provider supplies:\n'
            + '\n'.join(f'  - {name}: {key!r}' for name, key in orphans)
            + '\n\nA key no provider supplies is a check pricing a number it '
              'was never given (DP#32). Add it to run_path_ctx() so every '
              'production run provides it, or -- if it is a knob or an '
              'expectation that is genuinely the CALLER\'S to supply -- add it '
              'to CALLER_SUPPLIED with the reason.')

    def test_every_ctx_key_a_run_path_invariant_reads_comes_from_run_path_ctx(self):
        """Direction one, enforced strictly where it matters: a check that runs
        on EVERY production run may only read keys the production context
        provides -- or a per-check knob, whose default is the check's own and
        which cannot change which number it prices. A caller-supplied FACT here
        would be ``None`` on every real run, which is the no-op that made #896
        invisible."""
        walked = _walk_module()
        provided = _production_ctx_keys()
        missing = sorted(
            (name, key) for name in ti.RUN_PATH_INVARIANTS
            for key in walked[name]
            if key not in provided and key not in PER_CHECK_KNOBS)
        assert not missing, (
            'these RUN-PATH invariants read a ctx key run_path_ctx() does not '
            'provide, so on every production run it is absent:\n'
            + '\n'.join(f'  - {name}: {key!r}' for name, key in missing))

    def test_every_provided_key_is_read_or_declared(self):
        """Direction two: a key the context carries that nothing reads.

        A WARNING, not a failure -- and deliberately so. The hard direction
        above stops a check from pricing an absent key; this one stops the
        same defect arriving slowly, as a context that grows keys nobody reads
        (a rename leaves the old key behind and the check reads the new one
        from nowhere). The warning is emitted through ``warnings.warn`` so it
        lands in the pytest summary of every run, which is "the test's output"
        -- visible, ordered, and not lost in a passing scroll.
        """
        unread = ti.run_path_ctx(SimulationConfig(house_value=800_000.0,
                                                  mortgage_balance=400_000.0))
        _warn_on_unread_keys(_walk_module(), unread)
        # An exempted key that is now READ is a hiding place: the exemption
        # would let the next unread key through unnoticed.
        read_anywhere = set().union(*_walk_module().values())
        stale = sorted(set(INTENTIONALLY_CARRIED) & read_anywhere)
        assert not stale, (
            f'INTENTIONALLY_CARRIED still lists {stale}, which registered '
            'invariants DO read now. Delete the entry: a stale exemption is '
            'where the next unread key hides (#896).')

    def test_the_walk_is_not_blind(self):
        """A walk that sees no keys finds no orphans and certifies nothing.

        Pinned on two known reads: the estate check reads ``tax_province``
        (the #896 key) and the charge check reads ``house_value``. If either
        disappears from the walk, the audit has gone dark -- not the check.
        """
        walked = _walk_module()
        assert 'tax_province' in walked[CHECK]
        assert 'house_value' in walked['total_secured_debt_within_charge_limit']
        assert sum(len(k) for k in walked.values()) >= MIN_KEYS_SEEN

    def test_the_walk_refuses_a_ctx_use_it_cannot_interpret(self):
        """The walker fails loudly instead of under-reporting (#896's own shape:
        an empty answer that reads like a pass)."""
        source = (
            'def invariant(name):\n'
            '    return lambda fn: fn\n'
            '\n'
            '@invariant("opaque")\n'
            'def check_opaque(results, ctx):\n'
            '    return [k for k in ctx.items()]\n'
        )
        with pytest.raises(UnanalysableCtxUse, match='unrecognised use of ctx'):
            _walk_source(source)

    def test_the_walk_follows_a_handoff_to_a_module_helper(self):
        """``require_start_year(ctx, ...)`` reads ``start_year``; a check that
        reaches it only that way must be credited, or the walk would refuse a
        legitimate check for reading a key it does have a provider for."""
        source = (
            'def invariant(name):\n'
            '    return lambda fn: fn\n'
            '\n'
            'def helper(ctx, label):\n'
            '    return ctx.get("start_year")\n'
            '\n'
            '@invariant("via_helper")\n'
            'def check_via_helper(results, ctx):\n'
            '    return helper(ctx, "via_helper")\n'
        )
        assert _walk_source(source) == {'via_helper': {'start_year'}}


def _undeclared_unread_keys(walked: Dict[str, Set[str]],
                            ctx: Dict[str, object]) -> Set[str]:
    """Keys ``ctx`` provides that no registered invariant reads and that
    ``INTENTIONALLY_CARRIED`` does not declare."""
    read_anywhere: Set[str] = set().union(*walked.values())
    return {key for key in ctx
            if key not in read_anywhere and key not in INTENTIONALLY_CARRIED}


def _warn_on_unread_keys(walked: Dict[str, Set[str]],
                         ctx: Dict[str, object]) -> Set[str]:
    """Direction two, as the guard does it: warn about every key the context
    carries that nothing reads and nothing declares, and return them.

    The warning is emitted under ``simplefilter('always')`` ON PURPOSE. The
    suite runs ``filterwarnings = error``, so a bare ``warnings.warn`` at test
    time is a FAILURE -- which would invert the asymmetry #896 asks for: the
    missing-provider direction fails, the unread-key direction only warns.
    Restoring 'always' for the emit keeps it a warning in the pytest summary
    (verified: it appears there and the test still passes).
    """
    leaked = _undeclared_unread_keys(walked, ctx)
    if leaked:
        with warnings.catch_warnings():
            warnings.simplefilter('always')
            warnings.warn(
                'run_path_ctx() carries ctx key(s) that NO registered invariant '
                f'reads: {sorted(leaked)}. Either something should read them, or '
                'they are dead weight in every run\'s context. Declare a '
                'genuinely intentional key in INTENTIONALLY_CARRIED (with its '
                'reason) so the choice is recorded (#896).',
                stacklevel=2)
    return leaked


class TestTheLeakWarning:
    def test_an_unread_key_warns_and_the_test_still_passes(self):
        """The second direction, exercised rather than described: the guard
        WARNS about an unread key instead of failing, which is the difference
        between the two directions (#896)."""
        with pytest.warns(UserWarning, match='nobody_reads_this') as caught:
            leaked = _warn_on_unread_keys(_walk_module(),
                                          {'start_year': 2026,
                                           'nobody_reads_this': 1})
        assert leaked == {'nobody_reads_this'}
        assert 'INTENTIONALLY_CARRIED' in str(caught[0].message)

    def test_a_key_a_check_reads_is_not_a_leak(self):
        assert _warn_on_unread_keys(_walk_module(), {'start_year': 2026}) == set()

    def test_a_declared_key_is_not_a_leak(self, monkeypatch):
        monkeypatch.setitem(INTENTIONALLY_CARRIED, 'carried_on_purpose',
                            'declared for this test only')
        assert _warn_on_unread_keys(
            _walk_module(), {'carried_on_purpose': None}) == set()

    def test_the_advisory_survives_the_suites_error_filter(self):
        """``filterwarnings = error`` is the repo's setting. An advisory that
        raised under it would be a FAILURE, the opposite of the asymmetry #896
        asks for -- so the emit is pinned here under that exact filter."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('error')  # what the suite configures
            leaked = _warn_on_unread_keys(_walk_module(),
                                          {'nobody_reads_this': 1})
        assert leaked == {'nobody_reads_this'}
        assert caught and 'nobody_reads_this' in str(caught[0].message)


# ============================================================================
# 2. Registration is part of the fix, not a follow-up.
# ============================================================================

class TestRegistration:
    def test_the_estate_check_is_a_run_path_invariant(self):
        """A sixth decorator that is not in ``RUN_PATH_INVARIANTS`` is
        decoration: five names in the tuple is why this check never ran on any
        trajectory, and a fix that supplies its ctx without registering it
        would leave exactly that defect in place."""
        assert CHECK in ti.RUN_PATH_INVARIANTS

    def test_the_run_path_context_satisfies_it_on_a_real_household(self):
        """Behavioural, not structural: run ``assert_run_invariants`` -- the
        call the engine makes -- on a trajectory with a house, and confirm the
        estate check is actually EXERCISED by counting the estate pricings it
        made (a check that no-ops because a key was missing would count zero).

        Cost, measured on the 46-year golden household (terminal year only):
        see the PR body and ``RUN_PATH_INVARIANTS`` for the figures.
        """
        import objective
        from countries.canada.adapter import CanadaAdapter
        from simulation import FamilySimulation

        cfg = SimulationConfig(
            projection_years=3, house_value=800_000.0, mortgage_balance=400_000.0,
            mortgage_rate=0.05, heloc_rate=0.055, amortization_years=25,
            start_year=START_YEAR, investment_return=0.06, savings_rate=0.10,
            province='ontario',
            family_members=[{'role': 'primary', 'birth_year': 1980,
                             'gross_income': 150_000, 'retirement_age': 65,
                             'rrsp_room_accumulated': 0,
                             'tfsa_room_accumulated': 20_000}],
        )
        results = FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                                   use_readvanceable=False).run()

        priced: List[tuple] = []
        original = objective.compute_after_tax_estate

        def spy(rows, est_cfg):
            priced.append((est_cfg['tax']['province'], est_cfg['tax']['year']))
            return original(rows, est_cfg)

        objective.compute_after_tax_estate = spy
        try:
            ti.assert_run_invariants(results, cfg)
        finally:
            objective.compute_after_tax_estate = original

        assert priced, ('assert_run_invariants() never priced an estate: the '
                        'check is registered but no-ops, which is #896 with '
                        'the registry entry added and nothing else')
        # Issue #896: the TERMINAL year only -- the estate block is a terminal
        # snapshot, so it is the correct plan for exactly that year.
        assert priced == [('ontario', cfg.start_year + len(results) - 1)], (
            'the estate check must price the terminal year, at the contract\'s '
            f'declared province, and nothing else -- priced {priced!r}')

    def test_a_breach_reaches_the_run_path_as_an_error(self):
        """Enforcement, not narration: ``assert_run_invariants`` -- the call the
        engine makes -- must RAISE when the estate exceeds its balance sheet.
        A registered check whose breach never leaves the check is decoration
        with a tuple entry (#681's shape)."""
        import objective
        from countries.canada.estate import EstateResult

        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0, mortgage_balance=0.0,
                           total_debt=0.0)]
        cfg = SimulationConfig(projection_years=1, house_value=800_000.0,
                               start_year=START_YEAR)
        # A tax-free TFSA leg far past the balance sheet: net_estate is a
        # derived property, so the inflation goes in a component.
        inflated = EstateResult(tfsa=10_000_000.0)
        original = objective.compute_after_tax_estate
        objective.compute_after_tax_estate = lambda rows, est_cfg: inflated
        try:
            with pytest.raises(ti.InvariantBreachedError) as excinfo:
                ti.assert_run_invariants(rows, cfg)
        finally:
            objective.compute_after_tax_estate = original
        assert excinfo.value.invariant_name == CHECK, (
            'the breach must name the estate check; got '
            f'{excinfo.value.invariant_name!r}')


# ============================================================================
# 3. The province comes from the contract, or the check refuses.
# ============================================================================

def _rows(resp_balance: float = 0.0) -> List[YearResult]:
    return [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                       non_reg_acb=0.0, resp_balance=resp_balance)]


EAP_TERMS = {'resp_eap_taxable_portion': 1.0, 'resp_lump_sum_eap_tax_rate': 0.15}


class TestTheProvinceHasNoDefault:
    def test_a_ctx_without_a_province_REFUSES(self):
        """``ctx.get('tax_province', 'quebec')`` priced a household at the
        Quebec barème whenever nobody supplied the key -- including a contract
        that declares Ontario. A default that is a jurisdiction is not a
        fallback for absent input, it is an opinion about the taxpayer
        (DP#13/DP#32). The check now refuses.
        """
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'assumptions': dict(EAP_TERMS), 'estate': {}}
        with pytest.raises(ValueError, match='tax_province'):
            ti.run_invariant(CHECK, _rows(), ctx)

    def test_the_refusal_names_what_is_missing_and_where_it_comes_from(self):
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'assumptions': dict(EAP_TERMS), 'estate': {}}
        with pytest.raises(ValueError) as excinfo:
            ti.run_invariant(CHECK, _rows(), ctx)
        message = str(excinfo.value)
        assert "ctx['tax_province']" in message
        assert 'run_path_ctx' in message, (
            'the refusal must name the provider that supplies it, or the '
            'reader is sent to the wrong file')
        assert 'quebec' in message, (
            'the refusal must name the default it replaced, so a reader '
            'cannot reintroduce it as "harmless"')

    def test_an_empty_province_is_a_missing_province(self):
        """``''`` is not a jurisdiction: it would reach the tax layer and be
        resolved to something, which is the same silent default in a different
        costume."""
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'assumptions': dict(EAP_TERMS), 'tax_province': '   ', 'estate': {}}
        with pytest.raises(ValueError, match='tax_province'):
            ti.run_invariant(CHECK, _rows(), ctx)

    @pytest.mark.parametrize('province', ['quebec', 'ontario', 'qc', 'on'])
    def test_a_declared_province_prices_without_a_default(self, province):
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'assumptions': dict(EAP_TERMS), 'tax_province': province, 'estate': {}}
        assert ti.run_invariant(CHECK, _rows(), ctx) == []

    def test_the_declared_province_reaches_the_pricing(self):
        """The key is not merely required, it is USED: the province handed to
        ``compute_after_tax_estate`` is the one from the ctx.

        Without this, ``require_tax_province`` could return a hardcoded
        ``'quebec'`` and every test above would still pass."""
        import objective

        seen: List[str] = []
        original = objective.compute_after_tax_estate

        def spy(rows, est_cfg):
            seen.append(est_cfg['tax']['province'])
            return original(rows, est_cfg)

        objective.compute_after_tax_estate = spy
        try:
            ti.run_invariant(CHECK, _rows(), {
                'house_value': 800_000.0, 'start_year': START_YEAR,
                'assumptions': dict(EAP_TERMS), 'tax_province': 'ontario',
                'estate': {}})
        finally:
            objective.compute_after_tax_estate = original
        assert seen == ['ontario']

    def test_run_path_ctx_takes_the_province_from_the_contract(self):
        """The provider half: the run-path context reads the province the
        household declared, not a hardcoded one."""
        declared = SimulationConfig.from_dict({'tax': {'province': 'ontario'}})
        assert ti.run_path_ctx(declared)['tax_province'] == 'ontario'
        # The documented default survives as an INPUT default (`province`
        # still defaults to 'quebec' for a config that declares nothing), but
        # it reaches the check through the config, never through a ctx.get.
        assert ti.run_path_ctx(SimulationConfig())['tax_province'] == 'quebec'


# ============================================================================
# 4. The one regime the bound cannot cover, found by registering it.
# ============================================================================

class TestTheRegimesTheBoundCannotCover:
    """Registering the check on every run made it fire on trajectories it had
    never seen, and what it caught was MODEL asymmetries, not trajectory
    defects. Two regimes are exempt, and both are ANNOUNCED (logged, not
    ``warnings.warn``: a legitimate dated-purchase household must not fail the
    suite -- see the check's own comment) and skipped rather than reported as
    violations the model created:

      - ``mortgage_floor``: ``objective._estate_call_args`` floors the home's
        equity at zero (``max(0.0, house_value - mortgage)``) and passes only
        ``total_debt - mortgage`` as debt, so a mortgage larger than the
        declared property leaves the estate entirely and the estate then prices
        value the pre-tax balance sheet does not hold. No contract can reach it
        (the charge limit refuses a fresh LTV above 80%), so it is a hand-built
        ``SimulationConfig``;
      - ``pre_purchase``: the estate block is a TERMINAL snapshot
        (``contract_estate._map_estate`` bakes ``taxable_property_fmv`` for a
        death at the horizon), so per-year pricing values a property the
        household does not own yet. Measured on the example household plus its
        dated $400,000 rental: estate 1,392,799.68 against a balance sheet of
        1,054,504.98 in 2026, and no violation from 2031 on.

    Pinned here so the announcement cannot silently become a pass, nor spread
    to the years and households the bound does cover.
    """

    def test_a_mortgage_larger_than_the_property_is_named_not_reported(self, caplog):
        rows = [YearResult(year=1, total_assets=110_000.0, total_tfsa=110_000.0,
                           non_reg_acb=0.0, mortgage_balance=100_000.0,
                           total_debt=100_000.0)]
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS), 'estate': {}}
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ctx) == []
        message = caplog.text
        assert 'NOTHING priced' in message, (
            'the terminal year itself is exempt here, so the announcement must '
            'say that no year was priced -- not that the horizon was')
        assert 'house_equity' in message, (
            'the announcement must name the mechanism that makes the bound '
            'inapplicable, or the reader cannot tell a model gap from a bug')
        assert '2026' in message, 'the announcement must name the years'

    def test_the_bound_still_holds_where_the_property_covers_the_mortgage(self):
        """The carve-out is narrow: a property that covers the mortgage is
        bounded, and a genuinely broken bound is still reported."""
        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0, mortgage_balance=400_000.0,
                           total_debt=400_000.0)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS), 'estate': {}}
        with warnings.catch_warnings():
            warnings.simplefilter('error')  # any announcement is a failure here
            assert ti.run_invariant(CHECK, rows, ctx) == []
        assert ti.run_invariant(CHECK, rows, {**ctx, 'tolerance': -5_000_000.0})

    def test_the_years_it_did_not_price_are_NAMED(self, caplog):
        """#896: a control that prices one year of a horizon and reports only
        "no violation" is indistinguishable from one that priced them all. The
        years it did not price, and the mechanism, must be in the output."""
        rows = [YearResult(year=i, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0) for i in range(1, 5)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS), 'estate': {}}
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ctx) == []
        message = caplog.text
        assert f'TERMINAL year {START_YEAR + 3}' in message, (
            'the announcement must name the year it DID price')
        assert f'{START_YEAR}-{START_YEAR + 2}' in message, (
            'the announcement must name the years it did NOT price')
        assert 'terminal snapshot' in message, (
            'the announcement must say WHY those years are not priced')

    def test_a_single_year_horizon_prices_that_year_and_announces_no_skip(self, caplog):
        """With one year there is nothing to leave out, so there is no gap to
        announce -- and the bound is still asserted."""
        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS), 'estate': {}}
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ctx) == []
        # Cite review: `'NOT priced'` is not a substring of `'NOTHING priced'`,
        # so the first version of this guard passed even if the terminal-year
        # skip fired. Any announcement -- skip or priced-years note -- carries
        # the check's own name, so assert on THAT (and on both wordings).
        assert CHECK not in caplog.text, (
            f'a one-year horizon has nothing to leave out, so nothing should '
            f'be announced -- got {caplog.text!r}')
        assert 'NOT priced' not in caplog.text
        assert 'NOTHING priced' not in caplog.text
        assert ti.run_invariant(CHECK, rows, {**ctx, 'tolerance': -5_000_000.0})

    def test_the_violation_is_reported_at_the_terminal_year(self):
        """The year on the violation is the one that was priced."""
        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0),
                YearResult(year=2, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'tolerance': -5_000_000.0, 'estate': {}}
        violations = ti.run_invariant(CHECK, rows, ctx)
        assert [v.year for v in violations] == [START_YEAR + 1]


# ============================================================================
# 5. The balance sheet the estate is bounded by -- completed, not assumed.
# ============================================================================

class TestThePreTaxBalanceSheet:
    """Registering the check made its *assembly* matter too: the estate that
    ``objective._estate_call_args`` prices includes two things ``YearResult``
    does not carry -- the declared estate plan (so the tax is the contract's,
    not the undeclared default's) and the tax-free death benefit (ITA
    s.148(1), which exists only at death). A bound assembled without them
    refuses a legitimate household for holding money the model is right to
    price. Both are now supplied and measured."""
    def test_a_death_benefit_larger_than_the_balance_sheet_is_not_a_violation(self):
        """A renter with a policy: $0 of accounts, a $300,000 unsecured debt and
        a $250,000 death benefit. Without the benefit on the pre-tax side the
        sheet reads -300,000 while the estate reads -50,000 and the check
        reports a breach that is really its own omission."""
        rows = [YearResult(year=1, total_assets=0.0, total_tfsa=0.0,
                           non_reg_acb=0.0, total_debt=300_000.0,
                           heloc_balance=300_000.0)]
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {'life_insurance_death_benefit': 250_000.0}}
        with warnings.catch_warnings():
            warnings.simplefilter('error')  # no announcement, no violation
            assert ti.run_invariant(CHECK, rows, ctx) == []

    def test_the_declared_plan_reaches_the_pricing(self):
        """The plan is not merely accepted, it is USED: a declared
        non-designated principal residence must be the plan the estate is
        priced under, not ``_UNDECLARED_ESTATE_DEFAULTS`` (which designates it).
        A bound computed under a different plan than the objective's is not a
        bound on the objective's number."""
        import objective

        seen = []
        original = objective.plan_from_config

        def spy(est_cfg):
            plan = original(est_cfg)
            seen.append(plan.principal_residence_designated)
            return plan

        objective.plan_from_config = spy
        try:
            ti.run_invariant(CHECK, _rows(), {
                'house_value': 800_000.0, 'start_year': START_YEAR,
                'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
                'estate': {'principal_residence_designated': False}})
        finally:
            objective.plan_from_config = original
        assert seen == [False], (
            'the estate must be priced under the DECLARED plan; got '
            f'{seen!r}')

    def test_run_path_ctx_carries_the_configs_estate_plan(self):
        config = SimulationConfig(estate_data={
            'spousal_rollover': True,
            'life_insurance_death_benefit': 250_000.0,
        })
        assert ti.run_path_ctx(config)['estate'] == config.estate_data
        # ... and the objective is handed the SAME field, so the check and the
        # ranking cannot price different estates.
        import objective
        assert objective.objective_cfg(config)['estate'] is config.estate_data


class TestTheLastPurchaseYear:
    """``_last_property_purchase_year`` orders the pre-purchase skip window, so
    its edge cases are pinned directly (a pure function, DP#3/DP#11): a wrong
    ``None`` would silently disable the carve-out and refuse legitimate
    households, and a wrong year would skip bounded years."""

    def _cfg(self, properties):
        return SimulationConfig(properties=properties)

    def test_no_properties_means_nothing_is_dated(self):
        assert ti._last_property_purchase_year(self._cfg([])) is None

    def test_a_property_owned_from_year_zero_constrains_nothing(self):
        assert ti._last_property_purchase_year(
            self._cfg([{'id': 'home', 'kind': 'principal'}]) ) is None

    def test_the_LATEST_purchase_orders_the_window(self):
        """The estate snapshot prices every declared property from year 0, so
        the last purchase is what bounds the unboundable window."""
        years = {'properties': [
            {'id': 'rental', 'purchase': {'year': 2031}},
            {'id': 'cottage', 'purchase': {'year': 2040}},
            {'id': 'home'},
        ]}
        assert ti._last_property_purchase_year(self._cfg(years['properties'])) == 2040

    def test_a_sentinel_is_not_a_date(self):
        """0, a bool and a string are not calendar years; taking one would set
        the skip window from a value nobody declared (the #553/#896 shape)."""
        for bogus in (0, 1, True, '2031', None):
            cfg = self._cfg([{'id': 'x', 'purchase': {'year': bogus}}])
            assert ti._last_property_purchase_year(cfg) is None, bogus


class TestTheTerminalYearSkips:
    """The one year priced can itself be unboundable, and both reasons are
    announced rather than passed off as a verdict (#896)."""

    def test_an_empty_trajectory_prices_nothing_and_says_nothing(self):
        """A caller with no year has no balance sheet to price: not a verdict,
        and not a skip with a reason either."""
        assert ti.run_invariant(CHECK, [], {'house_value': 800_000.0,
                                            'start_year': START_YEAR,
                                            'tax_province': 'quebec',
                                            'assumptions': dict(EAP_TERMS),
                                            'estate': {}}) == []

    def test_a_purchase_AFTER_the_terminal_year_is_announced_not_priced(self, caplog):
        """The estate snapshot values a property bought after the household
        dies, while the balance sheet correctly holds no equity for it (#696).
        The terminal year is then unbounded too, and nothing is priced."""
        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'last_property_purchase_year': START_YEAR + 5,
               'tolerance': -5_000_000.0, 'estate': {}}  # would fire if a year were priced
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ctx) == []
        message = caplog.text
        assert 'NOTHING priced' in message
        assert str(START_YEAR + 5) in message, (
            'the announcement must name the purchase year that makes the '
            'terminal snapshot inapplicable')
        assert 'terminal snapshot' in message


class TestTheEstatePlanIsRequired:
    """``require_estate_plan`` (#896, Cite review on the diff).

    The same defect ``tax_province`` had, one key over: ``objective.
    plan_from_config`` resolves a missing block to
    ``_UNDECLARED_ESTATE_DEFAULTS``, which errs in BOTH directions -- so a ctx
    that never declared a plan could report a false green or a false refusal
    depending on what the household actually declared."""

    def _ctx(self, **overrides):
        base = {'house_value': 800_000.0, 'start_year': START_YEAR,
                'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS)}
        base.update(overrides)
        return base

    def test_a_ctx_without_a_plan_REFUSES(self):
        with pytest.raises(ValueError, match=r"ctx\['estate'\]"):
            ti.run_invariant(CHECK, _rows(), self._ctx())

    def test_the_refusal_names_the_key_the_provider_and_BOTH_directions(self):
        with pytest.raises(ValueError) as excinfo:
            ti.run_invariant(CHECK, _rows(), self._ctx())
        message = str(excinfo.value)
        assert "ctx['estate']" in message
        assert 'run_path_ctx' in message and 'config.estate_data' in message, (
            'the refusal must name the provider that supplies it, or the '
            'reader is sent to the wrong file')
        # Both directions, because they are different mistakes: one hides a
        # breach, the other invents one.
        assert 'registered_rolled_fraction' in message, (
            'the too-loose direction (more tax than a declared rollover -> a '
            'real breach passes) must be named')
        assert 'principal_residence_designated' in message, (
            'the too-tight direction (less tax than non-designated years -> a '
            'correct trajectory is refused) must be named')
        assert 'MORE' in message and 'LESS' in message

    def test_an_EMPTY_plan_is_accepted_and_is_the_objectives_own_plan(self):
        """`{}` is not an absence: it is what `objective_cfg` hands the
        objective for a config that declares no estate block, so the check and
        the objective price the SAME plan. Refusing it would refuse every
        hand-built `SimulationConfig` run -- the objective prices those
        happily."""
        import objective
        config = SimulationConfig(house_value=800_000.0, start_year=START_YEAR)
        from_run_path = ti.run_path_ctx(config)
        assert from_run_path['estate'] == {}
        assert objective.objective_cfg(config)['estate'] == from_run_path['estate']
        assert ti.run_invariant(CHECK, _rows(), from_run_path) == []

    def test_run_path_ctx_never_hands_the_check_an_absent_plan(self):
        """The refusal can only fire on a hand-built ctx: `run_path_ctx` always
        supplies `config.estate_data`, which is a dict on every config."""
        for config in (SimulationConfig(),
                       SimulationConfig.from_dict({}),
                       SimulationConfig(house_value=800_000.0)):
            assert isinstance(ti.run_path_ctx(config)['estate'], dict)


class TestTheContractMappedPlanCarriesTheInsuranceTerm:
    """Cite review, thread 2 on #898: is `life_insurance_death_benefit` the key
    a loaded contract actually carries?

    It is, and the check never reads the raw document. `contract_estate.
    _map_estate` WRITES that key (`"life_insurance_death_benefit": death_benefit`,
    contract_estate.py:465) after walking the contract's `estate.life_insurance[]`
    list through `_policy_coverage_end` (so a lapsed term policy pays nothing).
    `input_contract.to_internal_config` runs that mapping BEFORE
    `SimulationConfig` exists, so the raw `[]` is not the shape the invariant
    reads -- and a rename would fail HERE rather than silently price the
    death benefit at 0.
    """

    def test_estate_data_carries_the_mapped_death_benefit_not_the_raw_list(self):
        import contract_schema
        import input_contract
        from test_input_contract import _load_example, _two_generation_subset

        doc = _two_generation_subset(_load_example())
        contract_schema.validate_contract(doc)
        config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))

        estate_data = config.estate_data
        # Cite's plan question, production half: a contract-mapped plan is never
        # empty, so the run path can never hand the check `{}` (the value that
        # resolves to objective._UNDECLARED_ESTATE_DEFAULTS) for a household
        # whose contract declares an estate block. `require_estate_plan`
        # refuses ABSENCE; this asserts the mapper never produces the empty
        # "declared nothing" spelling for a contract that DID declare.
        assert estate_data, (
            'a contract with an estate block must map to a non-empty plan; an '
            'empty one would price the undeclared defaults on the run path')
        assert 'life_insurance_death_benefit' in estate_data, (
            'a contract-mapped plan must carry the death benefit under the key '
            f'this check reads -- it carries {sorted(estate_data)}')
        assert estate_data['life_insurance_death_benefit'] > 0.0, (
            'the reference contract declares in-force policies, so the mapped '
            'benefit must be non-zero; a 0.0 here is the silent zero that '
            'would tighten the bound')
        assert 'life_insurance' not in estate_data, (
            'the raw contract list must not leak into the mapped plan: the '
            'check reads the mapped scalar, not the document')
        # ... and the check prices it, so the term is live end to end.
        assert ti.run_path_ctx(config)['estate'] is config.estate_data


class TestThePlanRefusalIsNotMaskedByASkip:
    """Cite review, thread on trajectory_invariants.py:1261: the first version
    read the plan BELOW the RESP early return while its comment claimed it sat
    above. A missing plan must be named before any skip can answer `[]` in its
    place -- the #553 ordering rule, one key over."""

    def test_a_resp_skip_does_not_answer_for_a_missing_plan(self):
        rows = [YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS)}
        # Without the EAP rates the RESP no-op WOULD fire -- if it were reached
        # first. The absent plan must refuse instead of that skip.
        ctx.pop('assumptions')
        with pytest.raises(ValueError, match=r"ctx\['estate'\]"):
            ti.run_invariant(CHECK, rows, ctx)

    def test_a_resp_skip_still_fires_when_the_plan_is_declared(self):
        """The ordering fix did not turn the announced skip into a refusal."""
        rows = [YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'estate': {}}
        with pytest.warns(UserWarning, match='skipped'):
            assert ti.run_invariant(CHECK, rows, ctx) == []


class TestTheWalkerResolvesCtxByPosition:
    """Cite review: a helper's context parameter need not be called ``ctx``, and
    guessing the name would make the audit miss the keys it reads -- the
    under-reporting this walker exists to refuse."""

    def test_a_helper_with_a_differently_named_parameter_is_followed(self):
        source = (
            'def invariant(name):\n'
            '    return lambda fn: fn\n'
            '\n'
            'def helper(inner, label):\n'
            '    return inner.get("start_year")\n'
            '\n'
            '@invariant("via_odd_helper")\n'
            'def check_via_odd_helper(results, context):\n'
            '    return helper(context, "via_odd_helper")\n'
        )
        assert _walk_source(source) == {'via_odd_helper': {'start_year'}}
