"""Issue #553: a missing ``start_year`` must not price the estate on 2023 rates.

The estate invariant (``estate_value_never_exceeds_pretax_balance_sheet``)
prices the deemed-disposition tax at death, so it needs the projection's first
*calendar* year: ``YearResult.year`` is a 1-indexed relative offset, never a
calendar year (``objective.compute_after_tax_estate``'s own docstring). The
check read ``ctx.get('start_year', 0)``, so a ctx without that key asked the
tax layer for year **0** -- which is not a tax year at all.

What year 0 did depended on the province, which is how the defect stayed
invisible:

* Quebec (the *default* province) has a 2023 base table, and
  ``TaxDataProvider._load_year`` resolves any year below its earliest one to
  the nearest earlier base. Year 0 therefore came back as the **2023**
  brackets, the estate was priced, and the check returned a verdict -- a
  confident wrong number over a horizon that starts in 2026.
* Ontario has no 2023 provincial entry, so the same call raised
  ``ValueError: No tax data for canada/ontario/0``.

Same absent input, two answers, and the one that returned quietly is the one
that computed a real patrimony on a stale barème.

These tests pin the refusal: both provinces must refuse, identically, naming
``start_year``; and the tax layer must refuse a non-positive year rather than
substitute the earliest base table it happens to hold.
"""

import pytest

from trajectory_invariants import run_invariant
from year_result import YearResult


CHECK = 'estate_value_never_exceeds_pretax_balance_sheet'
PROVINCES = ('quebec', 'ontario')


def _rows():
    """A small trajectory with a house and money: the check has work to do."""
    return [
        YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                   non_reg_acb=0.0),
        YearResult(year=2, total_assets=520_000.0, total_tfsa=110_000.0,
                   non_reg_acb=0.0),
    ]


def _ctx(province, **overrides):
    # Issue #896: the plan is a pricing input now -- a hand-built ctx
    # declares it, like a contract does (`{}` = the same plan the objective
    # prices when a config declares no estate block).
    ctx = {'house_value': 800_000.0, 'tax_province': province, 'estate': {}}
    ctx.update(overrides)
    return ctx


# ============================================================================
# The invariant refuses, in both provinces, and says what it is missing.
# ============================================================================

@pytest.mark.parametrize('province', PROVINCES)
def test_the_estate_invariant_refuses_a_trajectory_with_no_start_year(province):
    """#553: a verdict priced at year 0 is a wrong number wearing a green tick.

    On the pre-fix code this raised for Ontario (an unhelpful data-layer
    ``No tax data for canada/ontario/0``) and *returned a verdict* for Quebec,
    priced on the 2023 table -- so the parametrised run failed on Quebec.
    """
    with pytest.raises(ValueError, match='start_year'):
        run_invariant(CHECK, _rows(), _ctx(province))


@pytest.mark.parametrize('province', PROVINCES)
def test_the_refusal_names_the_key_and_the_mechanism_not_a_year_zero(province):
    """The message has to be actionable: name the missing key, not the symptom.

    ``No tax data for canada/ontario/0`` sends the reader to the tax tables;
    the defect is in the caller that never supplied a start year.
    """
    with pytest.raises(ValueError) as excinfo:
        run_invariant(CHECK, _rows(), _ctx(province))
    message = str(excinfo.value)
    assert "ctx['start_year']" in message
    assert 'No tax data' not in message


@pytest.mark.parametrize('province', PROVINCES)
def test_an_explicit_none_is_refused_like_an_absent_key(province):
    """`ctx['start_year'] = None` is the same absence, and used to be worse:
    `None + 0` raised a bare TypeError from inside the year arithmetic."""
    with pytest.raises(ValueError, match='start_year'):
        run_invariant(CHECK, _rows(), _ctx(province, start_year=None))


# ============================================================================
# The refusal is not over-broad: a declared start year still prices the estate.
# ============================================================================

@pytest.mark.parametrize('province', PROVINCES)
def test_a_declared_start_year_still_runs_the_check(province):
    """Guards the fix against becoming a no-op, which would be the same
    silence in a different costume (DP#32)."""
    assert run_invariant(CHECK, _rows(), _ctx(province, start_year=2026)) == []


def test_the_check_still_fires_when_the_estate_exceeds_the_balance_sheet():
    """A verdict that cannot fail is not a verdict: drive the same code path
    with a tolerance the estate cannot meet (#489 does this for the RESP leg)."""
    violations = run_invariant(
        CHECK, _rows(), _ctx('quebec', start_year=2026, tolerance=-5_000_000.0))
    assert violations, 'the check ran but could not report a violation'
    # Issue #899: EVERY year is priced now (`_rows()` holds two), and each
    # violation carries its own CALENDAR year -- `start_year` + the index, never
    # `YearResult.year`'s 1-indexed offset (#896's original point, kept).
    assert [v.year for v in violations] == [2026, 2027], (
        'each priced year must be reported on its own calendar year: '
        'start_year 2026 + the index, never the YearResult offset')


# ============================================================================
# The run path always supplies the year, so the refusal cannot refuse a
# legitimate production run (the check is not in RUN_PATH_INVARIANTS anyway,
# but run_path_ctx is what a caller of it reaches for).
# ============================================================================

def test_run_path_ctx_supplies_a_start_year_from_the_config():
    from simulation_config import SimulationConfig
    from trajectory_invariants import require_start_year, run_path_ctx

    ctx = run_path_ctx(SimulationConfig())
    assert ctx['start_year'] == SimulationConfig().start_year
    # The bound the invariant enforces, not merely "positive": `> 0` accepted
    # 46, which `require_start_year` refuses (see
    # test_a_horizon_offset_start_year_is_refused). Asserted *through the gate*
    # rather than by restating 1000-9999 here, so a future tightening of the
    # gate cannot leave this certification behind: a config default of 46 now
    # makes this line fail instead of certifying a ctx whose every call raises.
    assert require_start_year(ctx, 'run_path_ctx') == ctx['start_year']


# ============================================================================
# The mechanism, not just the caller: year 0 must not resolve to 2023.
# ============================================================================

@pytest.mark.parametrize('province', PROVINCES)
def test_the_tax_layer_refuses_a_year_zero_instead_of_substituting_2023(province):
    """The invariant is one caller. The data layer's own fallback is what
    turned the sentinel `0` into a real barème: for Quebec (a 2023 base
    exists) it returned the 2023 table verbatim; for Ontario (no 2023
    provincial entry) it raised. Both must now refuse, for the same reason.
    """
    from tax_data import default_tax_provider

    provider = default_tax_provider()
    with pytest.raises(ValueError, match='not a taxation year'):
        provider._load_year(0, 'canada', province)
    with pytest.raises(ValueError, match='not a taxation year'):
        provider._load_year(-1, 'canada', province)


def test_a_real_year_still_resolves_in_both_provinces():
    """The guard is on the sentinel, not on the (documented) nearest-base
    fallback this codebase relies on for genuine historical years -- 2004
    federal limits, for one."""
    from tax_data import default_tax_provider

    provider = default_tax_provider()
    for province in PROVINCES:
        assert provider._load_year(2026, 'canada', province).year == 2026


# ============================================================================
# Two findings from the Cite review of #561 that the first version of this fix
# did not survive: an ordering bug inside the fix itself, and a docstring claim
# narrower than the truth. Both are the same mistake -- fixing the occurrence
# that was quoted instead of the class.
# ============================================================================

@pytest.mark.parametrize('province', PROVINCES)
def test_an_unpriced_resp_does_not_skip_the_refusal(province):
    """The RESP/EAP no-op used to run *before* the year refusal.

    An unpriced terminal RESP is itself a pricing decision (the check's
    docstring calls it "a different estate"), so taking the no-op first left a
    missing ``start_year`` silent on exactly the path the file calls
    price-affecting -- the defect, still there, one branch up.
    """
    rows = [YearResult(year=1, resp_balance=10_000.0, total_assets=10_000.0,
                       non_reg_acb=0.0)]
    ctx = {'house_value': 800_000.0, 'tax_province': province}
    with pytest.raises(ValueError, match="ctx\\['start_year'\\]"):
        run_invariant(CHECK, rows, ctx)


def test_the_estate_check_still_no_ops_without_a_house():
    """The refusal did not swallow the real applicability gate: with no
    property there is no balance sheet to assemble, so a no-op is right."""
    rows = [YearResult(year=1, total_assets=1_000.0)]
    assert run_invariant(CHECK, rows, {}) == []


def test_rrif_minimum_refuses_without_start_year():
    """It selects a year-versioned factor table by calendar year."""
    rows = [YearResult(year=1, primary_rrsp=500_000.0, drawdown_taxable=0.0)]
    with pytest.raises(ValueError, match='start_year'):
        run_invariant('rrif_minimum_fires_from_71', rows,
                      {'primary_birth_year': 1955})


def test_rrif_minimum_still_no_ops_without_a_birth_year():
    rows = [YearResult(year=1, primary_rrsp=500_000.0, drawdown_taxable=0.0)]
    assert run_invariant('rrif_minimum_fires_from_71', rows, {}) == []


def test_resp_wind_down_refuses_without_start_year():
    """It compares an absolute ``wind_down_year`` against ``cal_year``: a zero
    start_year slides that onto the 0-based horizon offset, the wind-down never
    fires, and the check reports a pass it never tested."""
    rows = [YearResult(year=1, resp_balance=50_000.0)]
    with pytest.raises(ValueError, match='start_year'):
        run_invariant('resp_winds_down_after_children_age_out', rows,
                      {'children_birth_years': [2000]})


def test_resp_wind_down_still_no_ops_without_children():
    rows = [YearResult(year=1, resp_balance=50_000.0)]
    assert run_invariant('resp_winds_down_after_children_age_out', rows, {}) == []


# ============================================================================
# Review round three: the bound must be the claim it makes, and one more
# check decides a verdict from the year.
# ============================================================================

def _provider():
    from tax_data import TaxDataProvider
    return TaxDataProvider()


@pytest.mark.parametrize('year', [46, 1, 202, 0, -1])
def test_the_tax_layer_refuses_anything_but_a_four_digit_year(year):
    """`year <= 0` was narrower than the message beside it: 46 is the shape of
    the projection offset and used to come back as a real barème."""
    with pytest.raises(ValueError, match='not a taxation year'):
        _provider()._load_year(year, 'canada', 'quebec')


@pytest.mark.parametrize('province', PROVINCES)
def test_a_horizon_offset_start_year_is_refused(province):
    with pytest.raises(ValueError, match='start_year'):
        run_invariant(CHECK, _rows(), _ctx(province, start_year=46))


def _mortgage_rows():
    """Opening 300k, 10k principal a year, force-zeroed in the 2028 sale."""
    return [
        YearResult(year=1, mortgage_balance=300_000.0, mortgage_principal=0.0),
        YearResult(year=2, mortgage_balance=290_000.0, mortgage_principal=10_000.0),
        YearResult(year=3, mortgage_balance=0.0, mortgage_principal=10_000.0),
        YearResult(year=4, mortgage_balance=0.0, mortgage_principal=0.0),
    ]


def test_mortgage_conservation_refuses_without_start_year():
    """The sale-year exemption is decided by the year: a zero year never
    reaches it, so every post-sale year is reported as a break."""
    with pytest.raises(ValueError, match='start_year'):
        run_invariant('mortgage_conserves_principal', _mortgage_rows(),
                      {'opening_mortgage_balance': 300_000.0,
                       'principal_sale': {'year': 2028}})


def test_mortgage_conservation_still_no_ops_without_a_mortgage():
    assert run_invariant('mortgage_conserves_principal', [], {}) == []


def test_mortgage_conservation_still_exempts_the_sale_years():
    ctx = {'start_year': 2026, 'opening_mortgage_balance': 300_000.0,
           'principal_sale': {'year': 2028}}
    assert run_invariant('mortgage_conserves_principal', _mortgage_rows(), ctx) == []


def test_mortgage_conservation_runs_without_a_sale_or_a_start_year():
    """No disposition, so the year never decides anything: with no
    `principal_sale` the year only labels a Violation, and the module docstring
    keeps a label-only reader a no-op. Refusing here would replace a real ledger
    check with a ValueError for a caller that would have been checked correctly.
    """
    violations = run_invariant(
        'mortgage_conserves_principal', _mortgage_rows(),
        {'opening_mortgage_balance': 300_000.0})
    assert violations, 'the ledger break must still be reported'
    assert violations[0].year == 2
