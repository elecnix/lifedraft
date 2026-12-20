"""Issue #489 (estate half): max_after_tax_estate ignored the RESP.

The terminal RESP balance reaches total_assets, and max_net_benefit prices it
as EAP-taxable (balance x taxable portion x rate), but the after-tax estate
omitted it: $10,000 more RESP moved the estate score by $0.00. Engine-driven:
SimulationConfig.from_dict -> FamilySimulation.run -> the objectives, with
fabricated round numbers and role-based names (DP#4/DP#15).
"""

import pytest

import objective
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation, SimulationConfig


def _config(resp_balance, portion=None, rate=None):
    assumptions = {
        'start_year': 2026, 'projection_years': 3,
        'investment_return': 0.055, 'salary_growth': 0.0,
        'inflation': 0.02, 'frozen_brackets': True,
    }
    if portion is not None:
        assumptions['resp_eap_taxable_portion'] = portion
    if rate is not None:
        assumptions['resp_eap_tax_rate'] = rate
    return {
        'family': {
            'members': [
                {'role': 'primary', 'birth_year': 1985, 'gross_income': 150_000,
                 'retirement_age': 65},
            ],
            'children': [{'birth_year': 2008}],
        },
        'assumptions': assumptions,
        'savings': {'rate': 0.10},
        'accounts': {'resp_current_balance': resp_balance, 'resp_pct': 0.0},
        'tax': {'province': 'qc'},
    }


def _run(resp_balance, **kw):
    sc = SimulationConfig.from_dict(_config(resp_balance, **kw))
    results = FamilySimulation(sc, adapter=CanadaAdapter(sc)).run()
    return sc, results


def _scores(resp_balance, **kw):
    sc, results = _run(resp_balance, **kw)
    cfg = objective.objective_cfg(sc)
    return (results[-1].resp_balance,
            objective.MAX_AFTER_TAX_ESTATE.fn(results, cfg),
            objective.MAX_NET_BENEFIT.fn(results, cfg))


def test_resp_moves_the_estate_by_its_after_eap_tax_value():
    resp0, estate0, _ = _scores(0)
    resp1, estate1, _ = _scores(10_000)
    assert resp0 == 0 and resp1 > 0
    # defaults: 60% taxable at 15%
    assert estate1 - estate0 == pytest.approx(resp1 * (1 - 0.60 * 0.15))


def test_both_objectives_price_the_resp_with_the_declared_rate():
    for rate in (0.15, 0.30):
        resp0, estate0, nb0 = _scores(0, portion=0.60, rate=rate)
        resp1, estate1, nb1 = _scores(10_000, portion=0.60, rate=rate)
        expected = resp1 * (1 - 0.60 * rate)
        assert estate1 - estate0 == pytest.approx(expected)
        # net benefit moves by the same RESP value (plus unrelated tax-leg
        # noise of zero: nothing else differs between the two runs)
        assert nb1 - nb0 == pytest.approx(expected)


def test_a_terminal_resp_without_declared_eap_rates_is_refused_not_priced_free():
    sc, results = _run(10_000)
    cfg = objective.objective_cfg(sc)
    del cfg['assumptions']['resp_eap_tax_rate']
    with pytest.raises(ValueError, match='resp_eap_tax_rate'):
        objective.compute_after_tax_estate(results, cfg)
