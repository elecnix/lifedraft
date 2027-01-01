"""Every account the household owns reaches its heirs (#774).

The estate left out the emergency reserve, the FHSAs and a deposit product, though all
three were in the household's total assets. The net benefit counted an FHSA without the
tax due on it at death.

The rule for an FHSA, "Death and FHSAs", Canada Revenue Agency: a surviving spouse can
move it to an RRSP or a RRIF without tax. Any other heir is taxed on its whole value.
https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/first-home-savings-account/death-and-fhsas.html
"""

import ast
import copy
import json
import re
from pathlib import Path

import pytest

import input_contract
import retirement_analysis
from objective import (
    compute_after_tax_estate, compute_net_benefit, objective_cfg, terminal_registered_tax,
)
from model_fidelity import active_approximations
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_765_optimizer_estate import household

ROOT = Path(__file__).resolve().parent.parent
FHSA = 40_000
RRSP = 100_000
GIC = {'id': 'gic', 'label': 'GIC', 'funding_source': 'non_reg', 'fund_amount': 50_000,
       'rate_schedule': [{'rate': 0.0}]}


def account(kind, owner, amount):
    """One of the example's accounts, with this owner and amount."""
    doc = json.loads((ROOT / 'examples/lifedraft/minimal-two-adult/input.json').read_text(
        encoding='utf-8'))
    found = copy.deepcopy(next(a for a in doc['accounts'] if a['kind'] == kind))
    other = 'p2' if owner == 'p1' else 'p1'
    found.update(id=f'{owner}_{kind}', owner=owner, beneficiary=other, holdings=[])
    found['balance']['amount'] = amount
    return found


def with_accounts(*accounts, reserve_in=None, rollover=False):
    doc = household()
    ids = [a['id'] for a in accounts]
    doc['accounts'] = [a for a in doc['accounts'] if a['id'] not in ids] + list(accounts)
    doc['estate']['default_spousal_rollover'] = rollover
    doc['household_budget']['annual_living_costs'] = 60_000  # so the reserve isn't spent
    if reserve_in is not None:
        doc['assumptions']['emergency_reserve'] = {
            'target_months': 1, 'held_in': reserve_in, 'instrument': 'cash',
            'rate': 0.0, 'replenish_priority': 1}
    return doc


def ran(doc, **settings):
    """One year, in which nothing grows."""
    cfg = SimulationConfig.from_dict({**input_contract.to_internal_config(doc), **settings})
    cfg.projection_years = 1
    return FamilySimulation(cfg).run(), objective_cfg(cfg)


def estate(doc, **settings):
    return compute_after_tax_estate(*ran(doc, **settings))


@pytest.mark.parametrize('kind', ['tfsa', 'rrsp', 'fhsa'])
def test_a_reserve_is_worth_what_its_account_is_worth(kind):
    """Setting money aside inside an account changes neither its value nor its tax."""
    accounts = [] if kind == 'tfsa' else [account(kind, 'p1', RRSP)]
    host = f'p1_{kind}'
    apart = ran(with_accounts(*accounts, reserve_in=host))
    together = ran(with_accounts(*accounts))
    assert apart[0][-1].emergency_reserve_balance > 0
    assert compute_after_tax_estate(*apart).net_estate == pytest.approx(
        compute_after_tax_estate(*together).net_estate, abs=0.01)
    assert compute_net_benefit(*apart) == pytest.approx(
        compute_net_benefit(*together), abs=0.01)


def test_a_reserve_still_held_after_fifty_years_reaches_the_heirs():
    """The whole projection. The household still has 3,320 set aside at the end."""
    estates = []
    for reserve_in in ('p1_tfsa', None):
        cfg = SimulationConfig.from_dict(
            input_contract.to_internal_config(with_accounts(reserve_in=reserve_in)))
        results = FamilySimulation(cfg).run()
        assert len(results) == 50
        held = results[-1].emergency_reserve_balance
        assert held == pytest.approx(3_320 if reserve_in else 0, abs=0.01)
        estates.append(compute_after_tax_estate(results, objective_cfg(cfg)).net_estate)
    assert estates[0] == pytest.approx(estates[1], abs=0.01)


def test_a_reserve_held_outside_every_account_is_in_the_estate():
    results, cfg = ran(with_accounts())
    before = compute_after_tax_estate(results, cfg).net_estate
    results[-1].emergency_reserve_balance += 10_000
    assert compute_after_tax_estate(results, cfg).net_estate - before == pytest.approx(
        10_000, abs=0.01)


def test_a_deposit_product_is_in_the_estate():
    """50,000 leaves the non-registered account, which has no gain, for a GIC at 0%."""
    doc = with_accounts()
    pot = next(a for a in doc['accounts'] if a['kind'] == 'non_reg')
    pot['balance']['amount'] = pot['acb'] = 60_000
    left, taken = estate(doc), estate(doc, deposit_product=GIC)
    assert taken.net_estate == pytest.approx(left.net_estate, abs=0.01)


def test_a_deposit_that_pays_more_than_the_account_is_worth_taking():
    """Nothing else grows and the deposit pays 4%. It was the worse plan before."""
    doc = with_accounts()
    pot = next(a for a in doc['accounts'] if a['kind'] == 'non_reg')
    pot['balance']['amount'] = pot['acb'] = 60_000
    paying = {**GIC, 'rate_schedule': [{'rate': 0.04}]}
    gain = estate(doc, deposit_product=paying).net_estate - estate(doc).net_estate
    assert 50_000 * 0.04 * 0.4 < gain < 50_000 * 0.04


@pytest.mark.parametrize('owner', ['p1', 'p2'])
def test_an_fhsa_left_to_an_heir_is_taxed_like_an_rrsp(owner):
    """Its whole value is income, on top of its owner's RRSP."""
    fhsa = estate(with_accounts(account('rrsp', owner, RRSP), account('fhsa', owner, FHSA)))
    rrsp = estate(with_accounts(account('rrsp', owner, RRSP + FHSA)))
    without = estate(with_accounts(account('rrsp', owner, RRSP)))
    assert fhsa.net_estate == pytest.approx(rrsp.net_estate, abs=0.01)
    assert without.net_estate < fhsa.net_estate < without.net_estate + FHSA


def test_an_fhsa_left_to_the_spouse_is_taxed_at_the_second_death():
    """The second to die owns the RRSP, so the FHSA is taxed on top of it."""
    first = 'p1' if ran(with_accounts())[1]['estate']['primary_dies_first'] else 'p2'
    second = 'p2' if first == 'p1' else 'p1'
    moved = estate(with_accounts(
        account('fhsa', first, FHSA), account('rrsp', second, RRSP), rollover=True))
    own = estate(with_accounts(account('rrsp', second, RRSP + FHSA), rollover=True))
    apart = estate(with_accounts(
        account('fhsa', first, FHSA), account('rrsp', second, RRSP), rollover=False))
    assert moved.net_estate == pytest.approx(own.net_estate, abs=0.01)
    assert moved.net_estate < apart.net_estate


@pytest.mark.parametrize('rollover', [True, False])
def test_an_fhsa_that_is_empty_at_the_start_follows_the_same_choice(rollover):
    """It can be filled during the projection."""
    doc = with_accounts(account('fhsa', 'p1', 0), account('fhsa', 'p2', 0), rollover=rollover)
    fraction = input_contract.to_internal_config(doc)['estate']['fhsa_rolled_fraction']
    assert fraction == (1.0 if rollover else 0.0)


def test_the_net_benefit_counts_the_tax_on_an_fhsa():
    results, cfg = ran(with_accounts(account('fhsa', 'p1', FHSA)))
    without = ran(with_accounts())
    tax = terminal_registered_tax(results, cfg)
    assert 0 < tax < FHSA
    assert compute_net_benefit(results, cfg) - compute_net_benefit(*without) == pytest.approx(
        FHSA - tax, abs=0.01)


def test_the_report_says_whose_tax_rate_prices_the_fhsa():
    told = []
    for accounts in ([account('fhsa', 'p1', FHSA)], []):
        cfg = SimulationConfig.from_dict(
            input_contract.to_internal_config(with_accounts(*accounts)))
        told.append('fhsa_taxed_at_its_owners_rate' in [
            limit.id for limit in active_approximations(cfg.to_dict())])
    assert told == [True, False]


def test_a_reserve_in_the_only_fhsa_is_taxed_to_the_second_adult():
    """The first adult has no FHSA and no RRSP. The second also leaves an RRSP of 100,000,
    so the reserve would be taxed less on the first adult's return."""
    fhsa, rrsp = account('fhsa', 'p2', 40_000), account('rrsp', 'p2', RRSP)
    apart = ran(with_accounts(fhsa, rrsp, reserve_in='p2_fhsa'))
    together = ran(with_accounts(fhsa, rrsp))
    assert apart[0][-1].emergency_reserve_balance > 0
    assert apart[0][-1].emergency_reserve_held_in == 'fhsa_spouse'
    for score in (lambda *run: compute_after_tax_estate(*run).net_estate, compute_net_benefit):
        assert score(*apart) == pytest.approx(score(*together), abs=0.01)


def test_the_printed_estate_adds_up_with_the_reserve(tmp_path, monkeypatch, capsys):
    """One run of the engine stands in for each run of the report."""
    doc = with_accounts(account('fhsa', 'p1', 40_000), reserve_in='p1_tfsa')
    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = 1
    results = FamilySimulation(cfg).run()
    monkeypatch.setattr(retirement_analysis, 'run_sim', lambda *args, **kwargs: (results, cfg))
    monkeypatch.setattr('sys.argv', ['retirement_analysis.py', '--input', str(path)])
    retirement_analysis.main()

    detail = capsys.readouterr().out.split('RRSP-meltdown:')[-1]
    def printed(label):
        amount, = re.findall(re.escape(label) + r' +\$ *(-?[\d,]+)', detail)
        return int(amount.replace(',', ''))
    assert printed('Reserve and deposits') == round(results[-1].emergency_reserve_balance) > 0
    parts = ['TFSA (tax-free)', 'Home equity (exempt)', 'Registered (RRSP/FHSA)', 'Non-reg',
             'Reserve and deposits', 'less debts']
    assert sum(map(printed, parts)) == pytest.approx(printed('GROSS ESTATE'), abs=3)


# --- The guard ---

# Every balance that ``total_assets`` adds up, and what the estate reads for it.
IN_THE_ESTATE = {
    'total_rrsp': ('primary_rrsp', 'spousal_rrsp', 'spouse_rrsp'),
    'total_tfsa': ('total_tfsa',),
    'resp_total': ('resp_balance',),
    'new_nonreg_bal': ('non_reg_balance',),
    'total_fhsa': ('primary_fhsa', 'spouse_fhsa'),
    'new_sm_investment': ('sm_investment_balance',),
    'new_lira_balance': ('lira_balance',),
    'new_lif_balance': ('lif_balance',),
    'new_emergency_reserve': ('emergency_reserve_balance',),
    'new_deposit_product_balance': ('deposit_product_balance',),
}
NOT_READ_FROM_THE_RESULT = {
    'property_equity_total': "the estate values each property itself, in `taxable_property_*` "
                             "and `property_gains`",
}


def balances_in_total_assets():
    tree = ast.parse((ROOT / 'simulation_state.py').read_text(encoding='utf-8'))
    sums = [node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
            and [getattr(target, 'id', None) for target in node.targets] == ['total_assets']]
    assert len(sums) == 1, 'total_assets is no longer one sum: update this guard'
    names = {node.attr for node in ast.walk(sums[0]) if isinstance(node, ast.Attribute)}
    names |= {node.id for node in ast.walk(sums[0]) if isinstance(node, ast.Name)}
    return names - {'ws', 'use_readvanceable'}


def test_every_balance_in_total_assets_is_accounted_for():
    """A new balance in ``total_assets`` belongs in the estate. Add it there, then to
    ``IN_THE_ESTATE``. If the estate gets it another way, say how in the other list."""
    assert balances_in_total_assets() == set(IN_THE_ESTATE) | set(NOT_READ_FROM_THE_RESULT)


@pytest.mark.parametrize('field', sorted(sum(IN_THE_ESTATE.values(), ())))
def test_the_estate_reads_each_of_them(field):
    """10,000 more in one account leaves more to the heirs, and at most 10,000."""
    results, cfg = ran(with_accounts())
    before = compute_after_tax_estate(results, cfg).net_estate
    setattr(results[-1], field, getattr(results[-1], field) + 10_000)
    assert 0 < compute_after_tax_estate(results, cfg).net_estate - before <= 10_000.01
