"""The optimizers score the same estate and net benefit as the whole configuration
(#765, #766).

``objective_cfg`` builds the settings every optimizer scores with. It left out the
sale of the home, the rentals and the first year, so a sold home was still in the
estate and the tax on claimed depreciation was not. It left out the electric cars too,
so their rebates were missing from the net benefit.

The last test records every setting these two read. It only sees the settings its
household has, so when one of them starts to read a new optional block, add that block
to ``everything()``.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.rate_model import build_rate_path
from countries.canada.strategies import STRATEGY_BALANCED
from net_benefit_legs import zev_incentive_total
from objective import (
    MAX_AFTER_TAX_ESTATE,
    MAX_NET_BENEFIT,
    compute_after_tax_estate,
    compute_net_benefit,
    objective_cfg,
)
from optimize import evaluate_strategy_with_simulation
from retirement_analysis import estate_of
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
HOME = 650_000
SELL = 2031
YEARS = 10


def household(*properties, **home):
    """Nothing grows, there is no debt, and the home has no gain. The household has
    2,000,000 in its TFSA and spends more than it earns, so each dollar received
    is one more dollar in that account at the end."""
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    doc['assumptions'].update(
        return_model={'type': 'fixed', 'rate': 0.0}, savings_rate=0.0,
        inflation=0.0, salary_growth=0.0, default_non_reg_yield=0.0)
    del doc['assumptions']['emergency_reserve']
    for person in doc['people']:
        for income in person['incomes']:
            income['employer_rrsp_match'] = None
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] in ('tfsa', 'non_reg')]
    for account in doc['accounts']:
        account['balance']['amount'] = 2_000_000 if account['kind'] == 'tfsa' else 0
        account['holdings'] = []
        if account['kind'] == 'non_reg':
            account['acb'] = 0
    doc['estate']['rollover_overrides'] = []
    doc['cash_flows'] = []
    doc['liabilities'] = []
    doc['household_budget'] = {'annual_living_costs': 220_000}
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = [70]
    next(p for p in doc['properties'] if p['kind'] == 'principal').update(home)
    doc['properties'] += properties
    return doc


def rental():
    """It cost 400,000. 100,000 of depreciation was claimed before the projection."""
    return {
        'id': 'rental', 'kind': 'rental', 'acb': 400_000,
        'value': {'amount': 400_000, 'as_of': '2026-06-30'},
        'owner': {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'p2', 'pct': 0.5}]},
        'designated_principal_residence_years': [],
        'rental': {'gross_rent_annual': 30_000, 'expenses_annual': 8_000,
                   'as_of': '2026-06-30',
                   'cca': {'capital_cost': 400_000, 'opening_ucc': 300_000,
                           'rate': 0.04}}}


SOLD = {'sale': {'year': SELL, 'selling_costs': 0}}


def written_on(doc, day):
    """The same document, with the date of the document and of its amounts moved."""
    doc = json.loads(
        json.dumps(doc).replace(doc['as_of'], day).replace('2026-06-30', day))
    assert doc['as_of'] == day
    return doc


def config(doc, years=YEARS):
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = years
    return cfg


def by_optimize(cfg):
    """The estate that ``optimize.py`` shows, and ranks the plan by."""
    row = evaluate_strategy_with_simulation(
        'plan', STRATEGY_BALANCED, cfg,
        build_rate_path('flat', 0.05, cfg.projection_years, 'variable', [0.05]),
        use_readvanceable=False, objective=MAX_AFTER_TAX_ESTATE)
    assert row['objective_score'] == row['after_tax_estate']
    return row['after_tax_estate']


def by_the_other_optimizers(cfg):
    """Grid, scipy, Monte Carlo and dynamic programming score this way."""
    return MAX_AFTER_TAX_ESTATE.evaluate(FamilySimulation(cfg).run(), objective_cfg(cfg))


def by_retirement_analysis(cfg):
    return estate_of(FamilySimulation(cfg).run(), cfg).net_estate


SCORED = pytest.mark.parametrize(
    'score', [by_optimize, by_the_other_optimizers, by_retirement_analysis])


@SCORED
def test_a_sold_home_is_counted_once(score):
    """Its 650,000 is in the TFSA, so the estate is the one of a home kept."""
    assert score(config(household(**SOLD))) == pytest.approx(
        score(config(household())), abs=0.01)


@SCORED
def test_a_growing_home_is_better_kept(score):
    """The home grows by 3% a year and the money from the sale doesn't grow at all.
    Sold in 2031 it leaves 650,000 x 1.03^5, and kept to 2035 650,000 x 1.03^9."""
    kept = score(config(household(appreciation_rate=0.03)))
    sold = score(config(household(appreciation_rate=0.03, **SOLD)))
    assert kept - sold == pytest.approx(HOME * (1.03 ** 9 - 1.03 ** 5), abs=0.01)


@SCORED
def test_the_sale_year_counts_from_the_first_year_of_the_projection(score):
    """From 2030 to 2033, with the sale in 2031."""
    def from_2030(**home):
        cfg = config(household(**home), years=4)
        cfg.start_year = 2030
        return score(cfg)
    assert from_2030(**SOLD) == pytest.approx(from_2030(), abs=0.01)


@pytest.mark.parametrize('rollover,tax', [
    (False, 2 * (54_345 * 0.2569 + (56_000 - 54_345) * 0.3069)),
    (True, 54_345 * 0.2569 + (58_523 - 54_345) * 0.3069 + (108_680 - 58_523) * 0.3612
           + (112_000 - 108_680) * 0.4112),
], ids=['half_for_each_adult', 'all_for_the_survivor'])
@SCORED
def test_claimed_depreciation_is_taxed_at_death(score, rollover, tax):
    """In a projection of one year, 4% of the 300,000 left is claimed on top of the
    100,000 claimed before. Death adds the 112,000 to income: half for each adult, or
    all of it on the survivor's return when the property passes to the spouse first."""
    # The combined rates of 2026: 14% federal up to 58,523 then 20.5%, less the 16.5%
    # abatement, with 14% in Quebec up to 54,345, 19% up to 108,680 and 24% after.
    # https://www.canada.ca/en/revenue-agency/services/tax/individuals/frequently-asked-questions-individuals/canadian-income-tax-rates-individuals-tax-years.html
    # https://www.revenuquebec.ca/en/individuals/income-tax-rates/
    claiming = household(rental())
    claiming['estate']['default_spousal_rollover'] = rollover
    without = copy.deepcopy(claiming)
    del without['properties'][-1]['rental']['cca']
    with_claims, no_claims = config(claiming, 1), config(without, 1)
    saved = (FamilySimulation(with_claims).run()[-1].total_tfsa
             - FamilySimulation(no_claims).run()[-1].total_tfsa)
    assert score(no_claims) + saved - score(with_claims) == pytest.approx(tax, abs=1)


CAR = {'id': 'car', 'acquisition_date': '2024-06-01', 'base_msrp': 45_000,
       'trim_msrp': 50_000, 'vehicle_class': 'car', 'propulsion': 'battery_electric',
       'is_lease': False}


def net_benefit_by_optimize(cfg):
    row = evaluate_strategy_with_simulation(
        'plan', STRATEGY_BALANCED, cfg,
        build_rate_path('flat', 0.05, cfg.projection_years, 'variable', [0.05]),
        use_readvanceable=False, objective=MAX_NET_BENEFIT)
    assert row['objective_score'] == row['net_benefit']
    return row['net_benefit']


def net_benefit_by_the_other_optimizers(cfg):
    return MAX_NET_BENEFIT.evaluate(FamilySimulation(cfg).run(), objective_cfg(cfg))


@pytest.mark.parametrize(
    'score', [net_benefit_by_optimize, net_benefit_by_the_other_optimizers])
def test_the_rebates_of_an_electric_car_are_in_the_net_benefit(score):
    """5,000 from Ottawa and 7,000 from Quebec for a car bought in June 2024.
    https://tc.canada.ca/en/road-transportation/innovative-technologies/electric-vehicles/incentives-zero-emission-vehicles-izev
    https://www.quebec.ca/en/transports/electric-transportation/financial-assistance-electric-vehicle/new-vehicle/amount-financial-assistance
    """
    before = written_on(household(), '2024-01-15')
    with_car = {**before, 'zev_purchases': [CAR]}
    assert score(config(with_car)) - score(config(before)) == pytest.approx(
        12_000, abs=0.01)


# --- The guard ---

class Reads(dict):
    """A settings block that records every key asked of it."""

    def __init__(self, block, seen, path=''):
        super().__init__(block)
        self.seen, self.path = seen, path

    def _read(self, key, value):
        path = f'{self.path}/{key}'
        if isinstance(value, dict):
            self.seen[path] = 'a block'
            return Reads(value, self.seen, path)
        self.seen[path] = value
        return value

    def __getitem__(self, key):
        return self._read(key, super().__getitem__(key))

    def get(self, key, default=None):
        return self[key] if key in self else default


def everything():
    """A household with each block the two read: a home that grows and is sold, a rental
    with depreciation, an electric car, an RESP still open at the end, and every account."""
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home.update(appreciation_rate=0.03, **SOLD)
    doc['properties'].append(rental())
    doc['zev_purchases'] = [{**CAR, 'acquisition_date': '2026-08-01'}]
    return config(doc, years=6)


@pytest.mark.parametrize('score, reads', [
    (compute_after_tax_estate,
     # Issue #899: the projection's start year is read from `tax.start_year`
     # (the `objective_cfg` key), and only falls back to
     # `assumptions.start_year` for a config that does not carry it
     # (`objective._projection_start_year`). Both spellings reach the same
     # household, so this guard declares the one the whole config and the
     # optimizer cfg both have.
     {'/property/principal_sale/year', '/properties', '/tax/start_year',
      '/assumptions/resp_lump_sum_eap_tax_rate'}),
    (compute_net_benefit,
     {'/zev_purchases', '/family/members', '/assumptions/capital_gains_inclusion'}),
], ids=['estate', 'net benefit'])
def test_the_optimizers_receive_every_setting_that_is_read(score, reads):
    """When one of the two reads a new setting, ``objective_cfg`` has to pass it."""
    cfg = everything()
    results = FamilySimulation(cfg).run()
    whole = cfg.to_dict()
    whole['tax']['start_year'] = cfg.start_year
    read, received = {}, {}
    expected = score(results, Reads(whole, read))
    scored = score(results, Reads(objective_cfg(cfg), received))
    assert reads <= set(read)
    assert received == read
    assert scored == expected


def test_the_household_of_the_guard_has_a_sold_home_depreciation_and_a_rebate():
    cfg = everything()
    estate = compute_after_tax_estate(FamilySimulation(cfg).run(), objective_cfg(cfg))
    assert estate.cca_recapture_tax > 0 and estate.house_equity == 0
    assert zev_incentive_total(cfg.to_dict()) > 0
