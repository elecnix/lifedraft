"""A single adult's last return holds everything they own (#878).

The estate was shared with a spouse who doesn't exist: the document's default rollover sent the RRSP to that spouse's
return, and half of a taxable account that was empty at the start. Both households are invented and load as documents.
"""
import copy

import pytest

from input_contract import to_internal_config
from objective import compute_after_tax_estate, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from tax_data import default_tax_provider
from test_tutorial_documents import DOCUMENTS

AS_OF = '2026-07-12'


def last_return(rollover, until_age, **changes):
    """The last year of the tutorial's first household without its home, the estate, and the tax on an income at death."""
    doc = {**copy.deepcopy(DOCUMENTS[0].values[0]), 'liabilities': [], 'properties': []}
    doc['estate']['default_spousal_rollover'] = rollover
    doc['decisions']['horizon']['until_age'] = until_age
    doc['people'][0].update(changes.pop('person', {}))
    doc.update(changes)
    config = SimulationConfig.from_dict(to_internal_config(doc))
    years = FamilySimulation(config).run()
    brackets = default_tax_provider().get_combined_brackets(2025 + len(years), 'quebec')
    return years[-1], compute_after_tax_estate(years, objective_cfg(config)), lambda income: tax_on_income(income, brackets)


@pytest.mark.parametrize('rollover', [True, False])
def test_the_answer_about_a_spouse_changes_nothing(rollover):
    """300,000 in an RRSP, and land that gained 200,000. Half of the gain is taxed on top of the RRSP."""
    rrsp = {'id': 'mine', 'kind': 'rrsp', 'owner': 'p1', 'balance': {'amount': 300_000, 'as_of': AS_OF}, 'acb': None,
            'beneficiary': None, 'successor_holder': None, 'holdings': []}
    land = {'id': 'land', 'owner': 'p1', 'kind': 'vacant_land', 'value': {'amount': 400_000, 'as_of': AS_OF},
            'acb': 200_000, 'designated_principal_residence_years': []}
    last, estate, tax = last_return(rollover, 47, accounts=[rrsp], properties=[land])
    assert last.primary_rrsp > 300_000
    assert estate.total_tax == pytest.approx(tax(last.primary_rrsp + 100_000), abs=0.01)


@pytest.mark.parametrize('rollover', [True, False])
def test_an_account_built_later_is_all_theirs(rollover):
    """100,000 of pay and no account at the start. The savings that the RRSP has no room for build a taxable one.

    Until #710 is fixed, a little goes to a spousal RRSP, which is taxed on the other return."""
    job = {'id': 'job', 'kind': 'employment', 'amount': 100_000, 'from': '2020-01-01', 'to': None}
    last, estate, tax = last_return(rollover, 59, person={'incomes': [job]})
    gain = (last.non_reg_balance - last.non_reg_acb) / 2
    assert last.primary_rrsp > 0 and gain > 30_000
    assert estate.total_tax == pytest.approx(tax(last.primary_rrsp + gain) + tax(last.spousal_rrsp), abs=0.01)
