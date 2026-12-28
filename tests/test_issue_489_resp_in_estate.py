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
        assumptions['resp_lump_sum_eap_tax_rate'] = rate
    return {
        'family': {
            'members': [
                {'role': 'primary', 'birth_year': 1985, 'gross_income': 150_000,
                 'retirement_age': 65},
            ],
            'children': [{'birth_year': 2026}],
        },
        'assumptions': assumptions,
        'savings': {'rate': 0.0},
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
    # Engine defaults: the WHOLE EAP is taxable (1.0, issue #894 / CRA RC4092)
    # at the declared 15% assumption.
    assert estate1 - estate0 == pytest.approx(resp1 * (1 - 1.0 * 0.15))


def test_both_objectives_price_the_resp_with_the_declared_rate():
    for rate in (0.15, 0.30):
        resp0, estate0, nb0 = _scores(0, portion=1.0, rate=rate)
        resp1, estate1, nb1 = _scores(10_000, portion=1.0, rate=rate)
        expected = resp1 * (1 - 1.0 * rate)
        assert estate1 - estate0 == pytest.approx(expected)
        # net benefit moves by the same RESP value (plus unrelated tax-leg
        # noise of zero: nothing else differs between the two runs)
        assert nb1 - nb0 == pytest.approx(expected)


def test_a_terminal_resp_without_declared_eap_rates_is_refused_not_priced_free():
    sc, results = _run(10_000)
    cfg = objective.objective_cfg(sc)
    del cfg['assumptions']['resp_lump_sum_eap_tax_rate']
    with pytest.raises(ValueError, match='resp_lump_sum_eap_tax_rate'):
        objective.compute_after_tax_estate(results, cfg)


def test_net_benefit_prices_an_resp_only_household_without_brackets_or_acb():
    """The RESP leg is balance x taxable portion x rate. It needs neither the
    terminal-year brackets nor the non-registered ACB, so a household whose only
    terminal pot is an RESP is not refused for lacking them."""
    from year_result import YearResult
    row = YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                     non_reg_acb=None)
    # oas_annual is declared because the capital-gains leg reads the OAS table
    # by cfg['tax']['start_year'] otherwise, RESP or not
    cfg = {'assumptions': {'resp_eap_taxable_portion': 1.0,
                           'resp_lump_sum_eap_tax_rate': 0.15, 'oas_annual': 0.0}}
    assert objective.compute_net_benefit([row], cfg) == pytest.approx(8_500.0)


def test_net_benefit_refuses_an_resp_without_its_eap_rates():
    from year_result import YearResult
    row = YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0)
    with pytest.raises(ValueError, match='resp_lump_sum_eap_tax_rate'):
        objective.compute_net_benefit(
            [row], {'assumptions': {'resp_eap_taxable_portion': 1.0,
                                    'oas_annual': 0.0}})


def test_the_estate_invariant_is_a_no_op_without_the_rates_an_resp_needs():
    """The registry's contract: a check whose context was not given returns []
    rather than raising, so one ctx can serve every check.

    Issue #894 review: the skip is NAMED (a warning naming the check and the
    missing keys) instead of a silent empty answer, because a guard that skips
    without saying so is indistinguishable from a guard that passes. The
    PRODUCTION ctx (`run_path_ctx`) now supplies both keys, so this warning is
    what a hand-built ctx -- this test -- gets."""
    from simulation_config import SimulationConfig
    from trajectory_invariants import run_invariant, run_path_ctx
    from year_result import YearResult

    name = 'estate_value_never_exceeds_pretax_balance_sheet'
    rows = [YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                       non_reg_acb=0.0)]
    ctx = {'house_value': 0.0, 'start_year': 2026,
           # Issue #896: the province and the estate plan are pricing inputs,
           # not defaults -- a hand-built ctx declares both, exactly like a
           # real contract does.
           'tax_province': 'quebec', 'estate': {}}

    with pytest.warns(UserWarning, match='skipped'):
        assert run_invariant(name, rows, ctx) == []

    # Half of the rates price nothing either -- and each half says so.
    for partial in ({'resp_lump_sum_eap_tax_rate': 0.15},
                    {'resp_eap_taxable_portion': 1.0,
                     'resp_lump_sum_eap_tax_rate': None}):
        with pytest.warns(UserWarning, match='skipped'):
            assert run_invariant(name, rows, {**ctx, 'assumptions': partial}) == []

    # With both rates the check RUNS: a tolerance the estate cannot meet is a
    # violation, so the empty lists above are skips and not vacuous passes.
    priced = {**ctx, 'assumptions': {'resp_eap_taxable_portion': 1.0,
                                     'resp_lump_sum_eap_tax_rate': 0.15}}
    assert run_invariant(name, rows, priced) == []
    assert run_invariant(name, rows, {**priced, 'tolerance': -20_000.0})

    # ... and the PRODUCTION ctx carries the keys, so the check is not dead
    # where it matters (it used to skip on every RESP trajectory).
    production = run_path_ctx(SimulationConfig.from_dict({}))
    assert production['assumptions']['resp_eap_taxable_portion'] == 1.0
    assert 'resp_lump_sum_eap_tax_rate' in production['assumptions']
