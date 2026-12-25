"""Issue #768: the estate counts the couple's share of its home, and all it owes.

Every expected amount is calculated by hand in the test. The home is worth 650,000.
``ca`` is the couple's child. The loans carry no interest unless a test says so.
"""

import pytest

import input_contract
import optimize
from calculator_household import SELL, START, both, config, household, money
from charge_limits import ChargeLimitExceededError
from config_serde import config_to_dict
from model_fidelity import FidelityContext, active_approximations
from output_plugins import _situation_summary
from objective import compute_after_tax_estate, objective_cfg
from scenario_overlay import apply_ltv_overlay, max_refinance_ltv
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import check_estate_le_pretax_balance_sheet, run_path_ctx

both_modes = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
HALF = {'joint': [{'person': 'p1', 'pct': 0.25}, {'person': 'p2', 'pct': 0.25},
                  {'person': 'ca', 'pct': 0.5}]}


def _mortgage(owner=None, balance=120_000, rate=0.0, years=10):
    return {'id': 'home_loan', 'owner': owner or both(), 'kind': 'mortgage',
            'balance': money(balance), 'rate': rate, 'rate_type': 'fixed',
            'amortization': {'years': years, 'payment_monthly': balance / years / 12},
            'renewal_date': '2036-09-01', 'term_start_date': '2025-09-01',
            'collateral': 'principal_residence'}


def _line(kind='heloc', limit=100_000):
    line = {'id': 'line', 'owner': both(), 'kind': kind, 'balance': money(0),
            'limit': limit, 'rate': 0.05, 'rate_type': 'variable',
            'collateral': 'principal_residence'}
    if kind == 'heloc':
        line.update(readvanceable=True, capitalize_interest=False,
                    deductibility={'investment_portion': 0.0, 'personal_portion': 1.0})
    return line


def _doc(*loans, owner=HALF, value=None, acb=None, sold=False):
    doc = household(loans=loans)
    home = doc['properties'][0]
    home['owner'] = owner or both()
    if value is not None:
        home['value'] = money(value)
    if acb is not None:
        home.update(acb=acb, designated_principal_residence_years=[])
    if sold:
        home['sale'] = {'year': SELL, 'selling_costs': 0}
    return doc


def _estate(doc, years=6, time_step='yearly', **options):
    cfg = config(doc, years)
    cfg.time_step = time_step
    results = FamilySimulation(cfg, **options).run()
    return results, compute_after_tax_estate(results, objective_cfg(cfg)), cfg


# ── The estate ────────────────────────────────────────────────────────────

@both_modes
def test_half_the_home_and_half_the_mortgage(time_step):
    """325,000 less the 24,000 left of the couple's 60,000 after six years."""
    _, estate, _ = _estate(_doc(_mortgage(HALF)), time_step=time_step)
    assert estate.house_equity == pytest.approx(325_000 - 24_000, abs=0.01)
    assert estate.debts == pytest.approx(0, abs=0.01)


@both_modes
def test_a_debt_larger_than_the_share_of_the_home_lowers_the_estate(time_step):
    """400,000 repaid over 25 years leaves 304,000 after six, on 162,500 of home."""
    quarter = {'joint': [{'person': 'p1', 'pct': 0.25}, {'person': 'ca', 'pct': 0.75}]}
    _, estate, _ = _estate(_doc(_mortgage(balance=400_000, years=25), owner=quarter),
                           time_step=time_step)
    assert estate.house_equity == 0
    assert estate.debts == pytest.approx(304_000 - 162_500, abs=0.01)


def test_a_document_without_a_home_has_nothing_to_share():
    doc = household()
    doc['properties'] = []
    _, estate, cfg = _estate(doc)
    assert (cfg.home_share, estate.house_equity) == (1.0, 0)


def test_someone_else_s_home_is_not_in_the_estate():
    _, estate, _ = _estate(_doc(owner='ca'))
    assert estate.house_equity == 0


def test_a_couple_that_owns_everything_counts_the_whole_home():
    _, estate, cfg = _estate(_doc(_mortgage(), owner=None))
    assert estate.house_equity == pytest.approx(650_000 - 48_000, abs=0.01)
    assert 'home_share' not in config_to_dict(cfg)['property']


def test_the_gain_at_death_uses_the_couples_share_of_the_cost():
    """Not designated. Half of a gain of 200,000 is taxed like a whole gain of 100,000."""
    _, half, _ = _estate(_doc(acb=450_000))
    _, whole, _ = _estate(_doc(acb=550_000, owner=None))
    assert half.taxable_property_tax > 0
    assert half.taxable_property_tax == pytest.approx(whole.taxable_property_tax, abs=0.01)


@pytest.mark.parametrize('loan', [_mortgage(HALF), _mortgage(), _mortgage(balance=500_000, years=25)],
                         ids=['half the mortgage', 'the whole mortgage', 'more than the share'])
def test_keeping_and_selling_leave_the_same_estate_on_the_day_of_the_sale(loan):
    """Nothing grows, the sale costs nothing and the gain is exempt."""
    years = SELL - START + 1
    _, kept, _ = _estate(_doc(loan), years)
    _, sold, _ = _estate(_doc(loan, sold=True), years)
    assert kept.net_estate == pytest.approx(sold.net_estate, abs=0.01)


def test_the_check_of_the_estate_uses_the_same_share():
    results, _, cfg = _estate(_doc(_mortgage(HALF)))
    context = run_path_ctx(cfg)
    assert context['home_share'] == 0.5
    assert check_estate_le_pretax_balance_sheet(
        results, {**context, 'assumptions': objective_cfg(cfg)['assumptions']}) == []


def test_the_share_survives_a_round_trip():
    cfg = config(_doc())
    assert SimulationConfig.from_dict(config_to_dict(cfg)).home_share == 0.5


# ── New borrowing: the lower of the two limits ────────────────────────────

def test_a_refinance_stays_within_the_couples_share():
    """80% of 325,000 is 260,000. The couple owes 60,000, so it can add 200,000. The
    lender alone would allow 400,000. With the 120,000 owed, that is 320,000 of 650,000."""
    doc = _doc(_mortgage(HALF))
    cfg, prop = config(doc), input_contract.to_internal_config(doc)
    assert max_refinance_ltv(prop) == pytest.approx(320_000 / 650_000)
    highest = apply_ltv_overlay(cfg, 320_000 / 650_000, refinance_amortization_years=25)
    assert highest.cash_out == pytest.approx(200_000)
    with pytest.raises(ChargeLimitExceededError, match="80% of the couple's own share"):
        apply_ltv_overlay(cfg, 0.55, refinance_amortization_years=25)


def test_the_lenders_limit_still_applies_when_it_is_the_lower_one():
    """The child owes 400,000 of the 500,000: the lender allows 20,000 more, and the
    couple's own share would allow 160,000."""
    most = {'joint': [{'person': 'p1', 'pct': 0.2}, {'person': 'ca', 'pct': 0.8}]}
    prop = input_contract.to_internal_config(_doc(_mortgage(most, balance=500_000, years=25)))
    assert max_refinance_ltv(prop) == pytest.approx(0.8)


@pytest.mark.parametrize('kind, key', [('heloc', 'margin_available'),
                                       ('line_of_credit', 'credit_facility_limit')])
def test_a_line_lends_up_to_the_couples_share(kind, key):
    """260,000 less the 200,000 it owes leaves 60,000 of the 100,000 limit."""
    prop = input_contract.to_internal_config(
        _doc(_mortgage(balance=200_000), _line(kind)))['property']
    assert prop[key] == pytest.approx(60_000)


def test_two_lines_share_what_the_couples_share_allows():
    second = {**_line('line_of_credit'), 'id': 'second_line'}
    prop = input_contract.to_internal_config(
        _doc(_mortgage(balance=120_000), _line(), second))['property']
    assert prop['margin_available'] == pytest.approx(100_000)
    assert prop['credit_facility_limit'] == pytest.approx(40_000)


def test_the_yearly_readvance_stays_within_the_couples_share():
    """250,000 over 25 years: 240,000 left after a year, so 20,000 of the 260,000."""
    results, _, _ = _estate(_doc(_mortgage(balance=250_000, years=25), _line()),
                            use_readvanceable=True)
    assert results[0].readvance_room == pytest.approx(20_000)


# ── The report ────────────────────────────────────────────────────────────

def _note(doc):
    cfg = input_contract.to_internal_config(doc)
    return [(a, a.findings_for(FidelityContext(cfg=cfg, objective_name=None)))
            for a in active_approximations(cfg) if a.id == 'home_owned_with_others']


def test_the_report_says_that_the_second_limit_is_our_assumption():
    (note, findings), = _note(_doc())
    assert findings == ["Counts 50% of the home: your document says that others own the rest."]
    assert 'our assumption, not a legal rule' in note.detail
    assert _note(_doc(owner=None)) == []


DRAWN = 'a home-equity line with a drawn balance, or a secured line of credit'
SHARE = "the couple's own share of the home"


@pytest.mark.parametrize('loans, owner, cash_out, causes', [
    ([_mortgage(HALF)], HALF, 200_000, [SHARE]),
    ([_mortgage(), _line('line_of_credit')], None, 300_000, [DRAWN]),
    ([_mortgage(HALF), _line('line_of_credit')], HALF, 100_000, [DRAWN, SHARE]),
    ([_mortgage()], None, 400_000, []),
], ids=['the share', 'a line', 'both', 'neither'])
def test_the_reports_give_the_largest_refinance_and_what_lowers_it(
        loans, owner, cash_out, causes, capsys):
    """80% of the home is 520,000: 400,000 above the 120,000 owed on it."""
    cfg = input_contract.to_internal_config(_doc(*loans, owner=owner))
    highest = max_refinance_ltv(cfg)
    optimize._print_headline_basis(cfg, highest)
    printed = capsys.readouterr().out
    assert [cause for cause in (DRAWN, SHARE) if cause in printed] == causes
    assert ('lower the maximum from 80% (cash-out $400,000)' in printed) == bool(causes)

    header = _situation_summary(cfg)
    assert header['max_cash_out'] == pytest.approx(cash_out)
    assert header['max_refinance_ltv'] == highest
