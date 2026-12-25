"""An exception to the spousal rollover covers what its account holds at death (#779).

The choices were turned into one share for all the registered accounts, weighted by their
balances at the start. An RRSP that grew to ten times its LIRA kept the weight of the start.
"""

import copy

import pytest

import input_contract
from model_fidelity import FidelityContext, active_approximations
from objective import _estate_call_args, compute_after_tax_estate, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_774_every_account_in_the_estate import account, with_accounts
from test_issue_776_empty_accounts_roll_over import EXAMPLE


def tax(income):
    """Combined tax of 2026 in Quebec, up to 181,440, with no credits: 14%, 20.5% and
    26% federal less the 16.5% abatement, and 14%, 19%, 24% and 25.75%.
    https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
    https://www.revenuquebec.ca/en/individuals/income-tax-rates/
    """
    assert income <= 181_440
    federal = [(0, 0.14), (58_523, 0.205), (117_045, 0.26)]
    quebec = [(0, 0.14), (54_345, 0.19), (108_680, 0.24), (132_245, 0.2575)]

    def progressive(brackets):
        ends = [start for start, _ in brackets[1:]] + [income]
        return sum(rate * max(0, min(end, income) - start)
                   for (start, rate), end in zip(brackets, ends))
    return progressive(federal) * (1 - 0.165) + progressive(quebec)


def excepted(doc, *ids):
    """These accounts don't follow the household's choice."""
    doc['estate']['rollover_overrides'] = [
        {'account': i, 'spousal_rollover': not doc['estate']['default_spousal_rollover']}
        for i in ids]
    return doc


def at_death(doc, **balances):
    """One year, then these balances on the last day."""
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = 1
    results = FamilySimulation(cfg).run()
    for name, amount in balances.items():
        setattr(results[-1], name, amount)
    results[-1].total_rrsp = (results[-1].primary_rrsp + results[-1].spousal_rrsp
                              + results[-1].spouse_rrsp)
    return compute_after_tax_estate(results, objective_cfg(cfg)).registered_tax


# The program rounds its combined rates, which moves 100,000 of income by about 1.
@pytest.mark.parametrize('ids, first, second', [
    ([], 0, 100_000),
    (['p1_lira'], 10_000, 90_000),
    (['p1_rrsp'], 90_000, 10_000),
    (['p1_rrsp', 'p1_lira'], 100_000, 0)], ids=['none', 'LIRA', 'RRSP', 'both'])
def test_each_account_follows_its_own_choice(ids, first, second):
    """Both start at 10,000. The RRSP holds 90,000 at death. What doesn't pass to the
    spouse is taxed on the first return, and the rest on the second."""
    doc = with_accounts(account('rrsp', 'p1', 10_000), account('lira', 'p1', 10_000),
                        rollover=True)
    assert at_death(excepted(doc, *ids), primary_rrsp=90_000, lira_balance=10_000,
                    lif_balance=0) == pytest.approx(tax(first) + tax(second), abs=2)


@pytest.mark.parametrize('ids, first, second', [
    ([], 0, 100_000), (['p2_spousal_rrsp'], 10_000, 90_000),
    (['p2_rrsp'], 90_000, 10_000)], ids=['none', 'spousal RRSP', 'RRSP'])
def test_the_same_when_the_spouse_dies_first(ids, first, second):
    spousal = {**account('spousal_rrsp', 'p2', 10_000), 'contributors': ['p1']}
    doc = with_accounts(account('rrsp', 'p2', 10_000), spousal, rollover=True)
    for person in doc['assumptions']['mortality']:
        person['assumed_death_age'] = 95 if person['person'] == 'p1' else 75
    assert at_death(excepted(doc, *ids), primary_rrsp=0, spouse_rrsp=90_000,
                    spousal_rrsp=10_000) == pytest.approx(tax(first) + tax(second), abs=2)


def test_fifteen_years_of_savings_do_not_change_what_an_exception_covers():
    """The issue's own case: the first adult's RRSP grows, and the LIRA hardly does."""
    doc = copy.deepcopy(EXAMPLE)
    doc['estate'].update(default_spousal_rollover=True)
    doc['accounts'] = [a for a in doc['accounts']
                       if a['kind'] not in ('lsif', 'lira') and a['id'] != 'p1_rrsp']
    doc['accounts'] += [account('rrsp', 'p1', 10_000), account('lira', 'p1', 10_000)]
    cfg = SimulationConfig.from_dict(
        input_contract.to_internal_config(excepted(doc, 'p1_lira')))
    cfg.projection_years = 15
    results = FamilySimulation(cfg).run()
    last = results[-1]
    assert last.primary_rrsp > 5 * last.lira_balance > 0
    plan = _estate_call_args(results, objective_cfg(cfg))['plan']
    assert plan.registered_rolled_fraction == pytest.approx(
        last.primary_rrsp / (last.primary_rrsp + last.lira_balance + last.lif_balance))


def notes(*ids, accounts=()):
    doc = copy.deepcopy(EXAMPLE)
    doc['estate'].update(default_spousal_rollover=True)
    doc['accounts'] += accounts
    cfg = input_contract.to_internal_config(excepted(doc, *ids))
    context = FidelityContext(cfg=cfg)
    return cfg, {a.id: a.findings_for(context) for a in active_approximations(cfg)
                 if a.id.startswith('rollover_exception')}


@pytest.mark.parametrize('ids, note, name', [
    (['p1_lsif'], 'rollover_exception_on_a_labour_fund', 'p1_lsif'),
    (['p2_lira'], 'rollover_exception_on_the_spouses_locked_in_account', 'p2_lira')],
    ids=['labour fund', "spouse's LIRA"])
def test_an_exception_without_effect_is_named(ids, note, name):
    """The labour-sponsored fund is in no balance (#643), but an exception on it moved the
    estate by 15,000."""
    cfg, shown = notes(*ids)
    assert list(shown) == [note]
    assert name in shown[note][0]
    assert set(cfg['estate']['registered_rolled_fractions'].values()) == {1.0}


def test_two_accounts_in_one_balance_are_approximate():
    """The projection keeps one balance for the two, so the start still sets their parts."""
    second = {**account('rrsp', 'p1', 70_000), 'id': 'old_rrsp'}
    cfg, shown = notes('old_rrsp', accounts=[second])
    assert cfg['estate']['registered_rolled_fractions']['rrsp'] == 0.75
    assert list(shown) == ['rollover_exception_shares_a_balance']
    assert 'old_rrsp' in shown['rollover_exception_shares_a_balance'][0]


def test_an_exception_that_is_followed_needs_no_note():
    assert notes('p1_rrsp')[1] == {}


def test_a_line_that_repeats_the_choice_is_no_exception():
    doc = copy.deepcopy(EXAMPLE)
    doc['estate'].update(default_spousal_rollover=True, rollover_overrides=[
        {'account': 'p1_lsif', 'spousal_rollover': True}])
    exceptions = input_contract.to_internal_config(doc)['estate']['rollover_exceptions']
    assert not any(exceptions.values())
