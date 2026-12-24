"""An account is reached through ``owned_accounts``, which names its owners (issue #602).

Code that read "the first entry" of a per-adult store left a second owner's
account out, or taxed a spouse's money as the primary's. This test rejects five
ways to write that again, outside ``owned_accounts.py`` and the storage helpers
in ``canada_state_accessors.py``:

- the key of a per-adult store, such as ``'adult_fhsa'``
- a call to an ``adult_*_slot`` function
- a field of ``YearWorkingState`` that holds one adult's account, by name
- ``primary_marginal_rate`` in a rule, or in ``rule_registry.py`` by a function
  that doesn't read ``spouse_marginal_rate`` too
- ``_accounts``, the private list of ``OwnedAccounts``, which has a first account

``KNOWN_SITES`` lists the functions that already did one of these when the test
was added. A use in another function fails, and so does an entry whose use is
gone. A second use of the same name in a listed function isn't seen. Move the
reader to ``OwnedAccounts`` instead of adding an entry.

Pots that no single adult owns, the RESPs and the non-registered account, are
not covered yet: their owners aren't recorded.
"""
from __future__ import annotations

import ast
import os
import re
import sys
from typing import Dict, Iterator, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

import repo_scan  # noqa: E402
from owned_accounts import OwnedAccounts  # noqa: E402
from rule_registry import YearWorkingState  # noqa: E402

INTERFACE = {'owned_accounts.py', 'canada_state_accessors.py'}

STORES = {'adult_rrsp', 'adult_tfsa', 'adult_fhsa', 'adult_lira', 'adult_lif'}

# The fields of YearWorkingState that hold one adult's balance, limits, terms or
# flows, or (``further_fhsa``) those of the adults after the first.
ACCOUNT_FIELDS = set("""
opening_rrsp_balance opening_rrsp_room opening_spousal_rrsp_balance opening_spouse_rrsp_balance
opening_spouse_rrsp_room opening_tfsa_primary_balance opening_tfsa_primary_room
opening_tfsa_spouse_balance opening_tfsa_spouse_room opening_fhsa_balance opening_fhsa_room
opening_fhsa_lifetime_used opening_fhsa_lifetime_limit opening_further_fhsa opening_lira_balance
opening_lira_birth_year opening_lira_jurisdiction opening_lira_reference_rate
opening_lira_conversion_year opening_lif_balance opening_lif_birth_year opening_lif_jurisdiction
opening_lif_reference_rate p_rrsp_actual s_rrsp_actual sp_rrsp_actual p_tfsa_actual
sp_tfsa_actual p_rrsp s_rrsp sp_rrsp p_tfsa sp_tfsa spend_draw_primary_rrsp spend_draw_spouse_rrsp
rrsp_refused_own rrsp_refused_spousal spouse_rrsp_refused new_rrsp_bal new_spousal_rrsp_bal new_spouse_rrsp_bal new_tfsa_p_bal
new_tfsa_sp_bal new_rrsp_room new_spousal_rrsp_room new_spouse_rrsp_room new_tfsa_p_room
new_tfsa_sp_room lif_maximum_withdrawal new_lira_balance new_lif_balance
new_lif_birth_year new_lif_jurisdiction new_lif_reference_rate fhsa_actual fhsa_overflow
further_fhsa_actual new_further_fhsa new_fhsa_bal new_fhsa_room new_fhsa_lifetime_used
""".split())

# The other fields named after a kind of account: ledgers, transfers, tax effects
# and an amount already kept by owner.
NOT_ONE_ACCOUNT = {
    'opening_rrsp_ledger', 'opening_heloc_rrsp_paydown', 'new_heloc_rrsp_paydown',
    'opening_resp_aip_rrsp_transferred', 'new_resp_aip_rrsp_transferred',
    'resp_aip_rrsp_transfer', 'rrsp_deduction_savings', 'rrsp_deduction_carried_forward',
    'rrsp_deduction_base', 'rrsp_refund', 'forced_lif_by_owner',
}

# These do hold one adult's figure. The scan reads names, not types, and
# ``FamilyState`` and ``YearResult`` have fields with the same names.
NAMES_SHARED_WITH_RESULTS = {'fhsa_lifetime_remaining', 'lif_withdrawal'}

# {file: {function: the uses it still has}}. A use is a store key, a call written
# with "()", or an attribute written with a leading dot.
KNOWN_SITES: Dict[str, Dict[str, str]] = {
    'rule_registry.py': {
        'from_state':
            '.opening_fhsa_balance .opening_fhsa_lifetime_limit .opening_fhsa_lifetime_used '
            '.opening_fhsa_room .opening_further_fhsa .opening_lif_balance '
            '.opening_lif_birth_year .opening_lif_jurisdiction .opening_lif_reference_rate '
            '.opening_lira_balance .opening_lira_birth_year .opening_lira_conversion_year '
            '.opening_lira_jurisdiction .opening_lira_reference_rate .opening_rrsp_balance '
            '.opening_rrsp_room .opening_spousal_rrsp_balance .opening_spouse_rrsp_balance '
            '.opening_spouse_rrsp_room .opening_tfsa_primary_balance .opening_tfsa_primary_room '
            '.opening_tfsa_spouse_balance .opening_tfsa_spouse_room .p_rrsp .p_tfsa .s_rrsp '
            '.sp_rrsp .sp_tfsa adult_fhsa adult_fhsa_slot() adult_lif_slot() adult_lira_slot() '
            'adult_rrsp_slot() adult_tfsa_slot()',
    },
    'rules_contributions.py': {
        '_deduction_base':
            '.opening_rrsp_balance .opening_spousal_rrsp_balance .opening_spouse_rrsp_balance',
        'apply_contribution_room':
            '.new_rrsp_room .new_spouse_rrsp_room .new_tfsa_p_room .new_tfsa_sp_room',
        'apply_contributions':
            '.new_rrsp_bal .new_rrsp_room .new_spousal_rrsp_bal .new_spousal_rrsp_room '
            '.new_spouse_rrsp_bal .new_spouse_rrsp_room .new_tfsa_p_bal .new_tfsa_p_room '
            '.new_tfsa_sp_bal .new_tfsa_sp_room .opening_rrsp_balance .opening_rrsp_room '
            '.opening_spousal_rrsp_balance .opening_spouse_rrsp_balance .opening_spouse_rrsp_room '
            '.opening_tfsa_primary_balance .opening_tfsa_primary_room '
            '.opening_tfsa_spouse_balance .opening_tfsa_spouse_room .p_rrsp .p_rrsp_actual '
            '.p_tfsa .p_tfsa_actual .rrsp_refused_own .rrsp_refused_spousal .s_rrsp '
            '.s_rrsp_actual .sp_rrsp .sp_rrsp_actual .sp_tfsa .sp_tfsa_actual '
            '.spouse_rrsp_refused',
        'apply_fhsa':
            '.fhsa_actual .fhsa_overflow .further_fhsa_actual .new_fhsa_bal '
            '.new_fhsa_lifetime_used .new_fhsa_room .new_further_fhsa .opening_fhsa_balance '
            '.opening_fhsa_lifetime_limit .opening_fhsa_lifetime_used .opening_fhsa_room '
            '.opening_further_fhsa',
        'apply_rrsp_ledger': '.p_rrsp_actual .s_rrsp_actual .sp_rrsp_actual',
    },
    'rules_debt.py': {
        '_sell_non_reg_for': '.primary_marginal_rate',
    },
    'rules_drawdown.py': {
        '_drawable_balance':
            '.new_fhsa_bal .new_lif_balance .new_lira_balance .new_rrsp_bal .new_spousal_rrsp_bal '
            '.new_spouse_rrsp_bal .new_tfsa_p_bal .new_tfsa_sp_bal',
        'apply_retirement_drawdown':
            '.lif_maximum_withdrawal .new_fhsa_bal .new_lif_balance .new_lira_balance '
            '.new_rrsp_bal .new_spousal_rrsp_bal .new_spouse_rrsp_bal .new_tfsa_p_bal '
            '.new_tfsa_sp_bal .primary_marginal_rate .spend_draw_primary_rrsp '
            '.spend_draw_spouse_rrsp',
        'apply_rrif_minimum':
            '.new_rrsp_bal .new_spousal_rrsp_bal .new_spouse_rrsp_bal .opening_rrsp_balance '
            '.opening_spousal_rrsp_balance .opening_spouse_rrsp_balance .spend_draw_primary_rrsp '
            '.spend_draw_spouse_rrsp',
    },
    'rules_growth.py': {
        'apply_deposit_product_growth': '.primary_marginal_rate',
        'apply_non_reg_growth': '.primary_marginal_rate',
        'apply_registered_growth':
            '.new_rrsp_bal .new_spousal_rrsp_bal .new_spouse_rrsp_bal .new_tfsa_p_bal '
            '.new_tfsa_sp_bal',
    },
    'rules_leverage.py': {
        'apply_heloc_tracing': '.p_rrsp_actual .p_tfsa_actual .s_rrsp_actual .sp_tfsa_actual',
        'apply_rrsp_refund_heloc_paydown':
            '.new_tfsa_p_bal .new_tfsa_p_room .new_tfsa_sp_bal .new_tfsa_sp_room',
        'apply_sm_interest': '.primary_marginal_rate',
    },
    'rules_management_fee.py': {
        '_opening_pot_balance':
            '.opening_fhsa_balance .opening_further_fhsa .opening_lif_balance '
            '.opening_lira_balance .opening_rrsp_balance .opening_spousal_rrsp_balance '
            '.opening_spouse_rrsp_balance .opening_tfsa_primary_balance '
            '.opening_tfsa_spouse_balance',
    },
    'rules_registered_plans.py': {
        '_reinvest_study_withdrawals':
            '.new_rrsp_bal .new_rrsp_room .new_spousal_rrsp_bal .new_spouse_rrsp_bal '
            '.new_spouse_rrsp_room .new_tfsa_p_bal .new_tfsa_p_room .new_tfsa_sp_bal '
            '.new_tfsa_sp_room .primary_marginal_rate',
        'apply_lira_lif':
            '.lif_maximum_withdrawal .new_lif_balance .new_lif_birth_year .new_lif_jurisdiction '
            '.new_lif_reference_rate .new_lira_balance .opening_lif_balance '
            '.opening_lif_birth_year .opening_lif_jurisdiction .opening_lif_reference_rate '
            '.opening_lira_balance .opening_lira_birth_year .opening_lira_conversion_year '
            '.opening_lira_jurisdiction .opening_lira_reference_rate',
        'apply_resp':
            '.new_rrsp_bal .new_rrsp_room .new_spouse_rrsp_bal .new_spouse_rrsp_room '
            '.primary_marginal_rate',
        'planned_lif_minimums':
            '.opening_lif_balance .opening_lif_birth_year .opening_lif_jurisdiction '
            '.opening_lif_reference_rate .opening_lira_balance',
    },
    'rules_retirement_income.py': {
        'apply_retirement_income':
            '.opening_rrsp_balance .opening_spousal_rrsp_balance .opening_spouse_rrsp_balance',
    },
    'rules_solvency.py': {
        'apply_solvency':
            '.fhsa_actual .further_fhsa_actual .new_rrsp_bal .new_spousal_rrsp_bal '
            '.new_spouse_rrsp_bal .new_tfsa_p_bal .new_tfsa_sp_bal .p_rrsp_actual .p_tfsa_actual '
            '.s_rrsp_actual .sp_rrsp_actual .sp_tfsa_actual',
        'drawable_liquidation_sources':
            '.new_rrsp_bal .new_spousal_rrsp_bal .new_spouse_rrsp_bal .new_tfsa_p_bal '
            '.new_tfsa_sp_bal .primary_marginal_rate',
    },
    'simulation.py': {
        '_run_monthly': 'adult_rrsp adult_rrsp_slot() adult_tfsa adult_tfsa_slot()',
        'simulate_year': 'adult_rrsp adult_rrsp_slot() adult_tfsa adult_tfsa_slot()',
    },
    'simulation_state.py': {
        '<module>': 'adult_fhsa adult_rrsp adult_tfsa',
        'initial': 'adult_fhsa adult_lif adult_lira adult_rrsp adult_tfsa',
        'simulate_year_pure':
            '.new_fhsa_bal .new_fhsa_lifetime_used .new_fhsa_room .new_further_fhsa '
            '.new_lif_balance .new_lif_birth_year .new_lif_jurisdiction .new_lif_reference_rate '
            '.new_lira_balance .new_rrsp_bal .new_rrsp_room .new_spousal_rrsp_bal '
            '.new_spouse_rrsp_bal .new_spouse_rrsp_room .new_tfsa_p_bal .new_tfsa_p_room '
            '.new_tfsa_sp_bal .new_tfsa_sp_room .opening_fhsa_lifetime_limit '
            '.opening_lira_birth_year .opening_lira_conversion_year .opening_lira_jurisdiction '
            '.opening_lira_reference_rate .rrsp_refused_own .rrsp_refused_spousal .sp_rrsp_actual '
            '.spouse_rrsp_refused adult_fhsa adult_lif adult_lira adult_rrsp adult_tfsa',
    },
}


def _uses(tree: ast.AST, is_rule: bool) -> Iterator[Tuple[str, str]]:
    """(enclosing function, use) for every use in one file."""
    def walk(node: ast.AST, function: str) -> Iterator[Tuple[str, str]]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, ast.Constant) and node.value in STORES:
            yield function, node.value
        elif isinstance(node, ast.Call):
            name = getattr(node.func, 'id', None) or getattr(node.func, 'attr', '')
            if re.fullmatch(r'adult_\w+_slot', name):
                yield function, f'{name}()'
        elif isinstance(node, ast.Attribute):
            if node.attr in ACCOUNT_FIELDS | {'_accounts'} or (is_rule and node.attr == 'primary_marginal_rate'):
                yield function, f'.{node.attr}'
        for child in ast.iter_child_nodes(node):
            yield from walk(child, function)
    yield from walk(tree, '<module>')


def _is_rule_file(path: str) -> bool:
    return os.path.basename(path).startswith('rules_')


def _first_rate_alone(tree: ast.AST) -> Set[Tuple[str, str]]:
    """The functions that read the first adult's rate and not the other's. What a rule
    asks of its context is in ``rule_registry.py``, where the rate has to be read."""
    found = set()
    for function in ast.walk(tree):
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            read = {n.attr for n in ast.walk(function) if isinstance(n, ast.Attribute)}
            if 'primary_marginal_rate' in read and 'spouse_marginal_rate' not in read:
                found.add((function.name, '.primary_marginal_rate'))
    return found


def _scan() -> Set[Tuple[str, str, str]]:
    found = set()
    for path in repo_scan.iter_source_files():
        if path in INTERFACE:
            continue
        tree = repo_scan._parse(repo_scan.ROOT, path)
        assert tree is not None, f'{path} does not parse'
        uses = set(_uses(tree, _is_rule_file(path)))
        if path == 'rule_registry.py':
            uses |= _first_rate_alone(tree)
        found |= {(path, function, use) for function, use in uses}
    return found


def _known() -> Set[Tuple[str, str, str]]:
    return {(path, function, use) for path, functions in KNOWN_SITES.items()
            for function, uses in functions.items() for use in uses.split()}


def test_no_new_code_reads_an_account_without_its_owner():
    new = sorted(_scan() - _known())
    assert not new, (
        'These read one adult\'s account, or the primary\'s tax rate, directly. '
        f'Use owned_accounts.OwnedAccounts, which names the owners: {new}')


def test_a_site_that_is_gone_leaves_the_list():
    gone = sorted(_known() - _scan())
    assert not gone, f'Remove these from KNOWN_SITES, so that they cannot come back: {gone}'


def test_every_listed_field_exists():
    missing = sorted(ACCOUNT_FIELDS - set(YearWorkingState.__dataclass_fields__))
    assert not missing, f'Remove these from ACCOUNT_FIELDS: {missing}'


def _unlisted(names) -> list:
    """The names that contain a kind of account and that no list above mentions."""
    listed = ACCOUNT_FIELDS | NOT_ONE_ACCOUNT | NAMES_SHARED_WITH_RESULTS
    return sorted(name for name in names
                  if re.search(r'(^|_)(rrsp|tfsa|fhsa|lira|lif)(_|$)', name)
                  and name not in listed)


def test_a_new_field_for_one_adults_account_is_covered():
    """A field with a new name must not escape the check."""
    unlisted = _unlisted(YearWorkingState.__dataclass_fields__)
    assert not unlisted, f'Read these through OwnedAccounts instead: {unlisted}'


def test_a_new_field_is_seen_whatever_its_prefix():
    new = ['new_fhsa_of_spouse', 'p_fhsa_actual', 'spouse_lif', 'tfsa_refused']
    assert _unlisted(new + ['p_rrsp_actual', 'readvance_interest']) == new


def test_the_scan_sees_each_forbidden_form():
    source = '''
def f(ws, ctx, canada):
    canada['adult_fhsa']
    canada_state_accessors.adult_lira_slot(canada, 0)
    ws.opening_fhsa_balance
    ctx.primary_marginal_rate
    accounts._accounts[0].balance
'''
    uses = {'adult_fhsa', 'adult_lira_slot()', '.opening_fhsa_balance', '._accounts'}
    tree = ast.parse(source)
    assert set(_uses(tree, is_rule=True)) == {('f', u) for u in uses | {'.primary_marginal_rate'}}
    assert set(_uses(tree, is_rule=False)) == {('f', u) for u in uses}


def test_the_context_cannot_hide_the_first_adults_rate():
    source = '''
class RuleContext:
    def one(self): return self.primary_marginal_rate
    def both(self, share):
        return share * self.primary_marginal_rate + (1 - share) * self.spouse_marginal_rate
'''
    assert _first_rate_alone(ast.parse(source)) == {('one', '.primary_marginal_rate')}


def test_the_collection_offers_no_list_without_a_group():
    """``accounts.accounts[0]`` would be the first account again."""
    public = {name for name in vars(OwnedAccounts) if not name.startswith('_')}
    public |= {name for name in OwnedAccounts.__dataclass_fields__ if not name.startswith('_')}
    assert public == {'person_limits', 'person_groups', 'from_state', 'each', 'total',
                      'total_without_children', 'limits', 'capacity', 'with_balance',
                      'with_limits', 'contribute', 'fill'}
    # Nor may it be read as a list itself: accounts[0], next(iter(accounts)).
    assert not {'__getitem__', '__iter__'} & set(dir(OwnedAccounts))
