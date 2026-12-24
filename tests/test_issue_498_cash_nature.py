#!/usr/bin/env python3
"""Issue #498: a non_reg account can declare that it holds cash, and then it
earns its own interest rate instead of the portfolio rate.

Before #498 every ``non_reg`` account compounded at the model's DP#27 after-tax
rate (``rules_growth.apply_non_reg_growth``), so a savings account paying 3%
interest earned the equity return in the projection. Only the emergency-reserve
sleeve escaped the portfolio rate.

The new shape, on one ``accounts[]`` entry:

    "nature": "cash", "interest_rate": 0.03

What these tests pin, one test per rule:

- absent ``nature`` changes nothing (DP#13): the config carries no cash entry
  and the golden household is byte-identical;
- a cash account grows at ``interest_rate * (1 - marginal rate)``, not at the
  model's rate, through the real fold (DP#11);
- a reserve ``held_in`` the cash account keeps its own ``emergency_reserve.rate``
  for the carved sleeve, and only the rest of the account is the cash share;
- every incoherent declaration is refused by ``input_contract.load_and_map``
  (DP#32): a negative rate, a rate without the cash nature, the cash nature
  without a rate, the cash nature on a registered account, the cash nature with
  holdings or a portfolio ``expected_return``/``mer``, and a reserve held in an
  account declared ``invested``.

All data is the shipped synthetic example contract or fabricated round numbers
(DP#4/DP#15).
"""

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest

import contract_schema
import input_contract as ic
import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
import trajectory_invariants
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState
from contract_errors import ContractAdaptationError

_KEEP = {"p1", "p2", "ca", "cb"}
_YEARS = 5
_CASH_ID = "joint_nonreg"
_OPENING_NONREG = 85_000


def _owners(acc):
    o = acc["owner"]
    if isinstance(o, str):
        return {o}
    if "joint" in o:
        return {j["person"] for j in o["joint"]}
    return {o["person"]}


def _example_doc():
    """The shipped synthetic example contract, trimmed to the p1/p2 household.
    Its one surviving non_reg account is the joint $85,000 ``joint_nonreg``."""
    with open(contract_schema.EXAMPLE_PATH) as f:
        doc = copy.deepcopy(json.load(f))
    doc["people"] = [p for p in doc["people"] if p["id"] in _KEEP]
    for p in doc["people"]:
        p["relationships"] = [r for r in p["relationships"] if r["person"] in _KEEP]
    doc["accounts"] = [a for a in doc["accounts"] if _owners(a) <= _KEEP]
    return doc


def _account(doc, account_id):
    (acc,) = [a for a in doc["accounts"] if a["id"] == account_id]
    return acc


def _as_savings(acc, rate):
    """Turn an account into a savings account: no fund holdings, cost = value."""
    acc["holdings"] = []
    acc["acb"] = acc["balance"]["amount"]
    acc["nature"] = "cash"
    acc["interest_rate"] = rate


def _strip_to_cash_value(acc):
    """The same account without a declared nature: no holdings, cost = value."""
    acc["holdings"] = []
    acc["acb"] = acc["balance"]["amount"]


def _load(doc, tmp_path):
    """The ONE loading boundary: write the document and read it back through
    ``input_contract.load_and_map`` (validation + mapping)."""
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(doc))
    return ic.load_and_map(str(path))


def _run(doc, tmp_path, *, time_step="yearly"):
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    cfg.projection_years = _YEARS
    cfg.time_step = time_step
    sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
    return cfg, sim.run()


# ── absence changes nothing (DP#13) ───────────────────────────────────────────

def test_absent_nature_maps_to_no_cash_entry(tmp_path):
    cfg = SimulationConfig.from_dict(_load(_example_doc(), tmp_path))
    assert cfg.account_non_reg_cash == {}
    assert SimState.initial(cfg).non_reg_cash_share == 0.0


def test_golden_unchanged_without_a_cash_account():
    from test_golden_trajectory_581 import _run as _golden_run, golden_household_config

    golden = golden_household_config()
    assert SimulationConfig.from_dict(copy.deepcopy(golden)).account_non_reg_cash == {}
    assert _golden_run(golden)[-1].total_assets == 11621510.459504452


def test_declared_invested_nature_is_byte_identical_to_absent(tmp_path):
    absent_doc = _example_doc()
    invested_doc = _example_doc()
    _account(invested_doc, _CASH_ID)["nature"] = "invested"
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, absent = _run(absent_doc, tmp_path / "a")
    _, invested = _run(invested_doc, tmp_path / "b")
    assert [r.non_reg_balance for r in invested] == [r.non_reg_balance for r in absent]


# ── load_and_map transports the new shape ─────────────────────────────────────

def test_load_and_map_transports_nature_and_rate(tmp_path):
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), 0.03)
    mapped = _load(doc, tmp_path)
    assert mapped["accounts"]["non_reg_cash"] == {
        "balance": _OPENING_NONREG, "rate": 0.03, "all_cash": True}
    cfg = SimulationConfig.from_dict(mapped)
    assert cfg.account_non_reg_cash["rate"] == 0.03
    # DP#24: the entry round-trips through the config's own serialisation.
    assert SimulationConfig.from_dict(cfg.to_dict()).account_non_reg_cash == \
        cfg.account_non_reg_cash


# ── a cash account grows at its own rate, not the model's ─────────────────────

@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_cash_account_grows_at_its_rate_not_the_model_rate(tmp_path, time_step):
    """Same account, same balance, same cost, run three ways: without a nature
    (the model's rate), declared cash at 0%, and declared cash at 3%.

    The 0% run does not grow its pot in year 1, so its year-1 balance IS the
    pre-growth pot every run shares (contributions land before growth). The 3%
    run must then be exactly that pot times ``1 + 0.03 * (1 - marginal)``, and
    the model run must earn more than that."""
    runs = {}
    for label, declare in (("model", _strip_to_cash_value),
                           ("cash0", lambda a: _as_savings(a, 0.0)),
                           ("cash3", lambda a: _as_savings(a, 0.03))):
        doc = _example_doc()
        declare(_account(doc, _CASH_ID))
        (tmp_path / label).mkdir()
        runs[label] = _run(doc, tmp_path / label, time_step=time_step)
    cfg_m, model = runs["model"]
    _, cash0 = runs["cash0"]
    _, cash3 = runs["cash3"]

    assert cfg_m.investment_return > 0.03, "fixture drift: the model rate must exceed 3%"
    marginal = cash3[0].primary_marginal
    assert 0 < marginal < 1
    cash_rate = 0.03 * (1 - marginal)

    if time_step == "yearly":
        # Issue #306: the year's RRSP refund is booked AFTER growth and fills
        # TFSA room first. This fixture has TFSA room for it, so the refund is
        # in the TFSA, never in the non-reg pot, and the year-1 non-reg
        # balance is still the pre-growth pot every run shares.
        refund = cash0[0].rrsp_tax_savings
        assert refund > 0
        assert cash3[0].rrsp_tax_savings == pytest.approx(refund)
        pre_growth = cash0[0].non_reg_balance
        assert cash3[0].non_reg_balance == pytest.approx(
            pre_growth * (1 + cash_rate), rel=1e-12)
        # The model's after-tax rate on the same pot is well above the cash rate.
        assert model[0].non_reg_balance / pre_growth - 1 > 2 * cash_rate
    assert cash0[0].non_reg_balance < cash3[0].non_reg_balance < model[0].non_reg_balance
    # The gap keeps widening: the cash account never drifts to the model rate.
    gaps = [m.non_reg_balance - c.non_reg_balance for m, c in zip(model, cash3)]
    assert all(b > a for a, b in zip(gaps, gaps[1:])), gaps

    # Only the non_reg pot moved; money conservation and ACB <= FMV hold.
    for field in ("total_rrsp", "total_tfsa", "lira_balance", "lif_balance"):
        assert getattr(model[0], field) == getattr(cash3[0], field), field
    for name in ("no_nan_or_inf", "no_negative_balances", "acb_le_fmv"):
        trajectory_invariants.assert_invariant(name, cash3)


def test_cash_interest_after_tax_accretes_to_acb(tmp_path):
    """DP#19: retained after-tax interest is new money in the account, so it
    becomes cost; a cash account with cost == value stays at cost == value."""
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), 0.03)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    state = SimState.initial(cfg)
    assert state.non_reg_cash_share == 1.0
    assert state.non_reg_acb == state.non_reg_balance
    cfg.projection_years = _YEARS
    results = FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()
    for r in results:
        assert r.non_reg_acb == pytest.approx(r.non_reg_balance, rel=1e-12)


def test_cash_share_is_the_cash_accounts_part_of_the_pot(tmp_path):
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), 0.02)
    invested = copy.deepcopy(_account(doc, _CASH_ID))
    for key in ("nature", "interest_rate"):
        invested.pop(key)
    invested["id"] = "joint_brokerage"
    invested["balance"]["amount"] = 255_000
    invested["acb"] = 200_000
    doc["accounts"].append(invested)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.account_non_reg_cash == {
        "balance": _OPENING_NONREG, "rate": 0.02, "all_cash": False}
    assert SimState.initial(cfg).non_reg_cash_share == pytest.approx(0.25)


def test_two_cash_accounts_blend_their_rates_by_balance(tmp_path):
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), 0.02)
    second = copy.deepcopy(_account(doc, _CASH_ID))
    second["id"] = "joint_savings"
    second["balance"]["amount"] = 15_000
    second["acb"] = 15_000
    second["interest_rate"] = 0.04
    doc["accounts"].append(second)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.account_non_reg_cash["balance"] == 100_000
    assert cfg.account_non_reg_cash["rate"] == pytest.approx(0.023)


def test_empty_cash_accounts_with_different_rates_are_refused(tmp_path):
    """Two $0 cash accounts at different rates: no balance says which rate the
    future money earns, so the blend is unknowable and refused (DP#32)."""
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    _as_savings(acc, 0.02)
    acc["balance"]["amount"] = 0
    acc["acb"] = 0
    second = copy.deepcopy(acc)
    second["id"] = "joint_savings"
    second["interest_rate"] = 0.04
    doc["accounts"].append(second)
    with pytest.raises(ContractAdaptationError, match="interest_rate"):
        _load(doc, tmp_path)


def test_empty_cash_accounts_with_one_rate_keep_it(tmp_path):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    _as_savings(acc, 0.02)
    acc["balance"]["amount"] = 0
    acc["acb"] = 0
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.account_non_reg_cash == {"balance": 0, "rate": 0.02, "all_cash": True}
    # An empty pot that is all cash: the money that arrives in it is cash.
    assert SimState.initial(cfg).non_reg_cash_share == 1.0


def test_empty_mixed_pot_has_no_cash_share(tmp_path):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    _as_savings(acc, 0.02)
    acc["balance"]["amount"] = 0
    acc["acb"] = 0
    invested = copy.deepcopy(acc)
    for key in ("nature", "interest_rate"):
        invested.pop(key)
    invested["id"] = "joint_brokerage"
    doc["accounts"].append(invested)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.account_non_reg_cash["all_cash"] is False
    assert SimState.initial(cfg).non_reg_cash_share == 0.0


# ── the reserve keeps priority over the account's rate ───────────────────────

def _reserve_in_cash_doc(*, reserve_rate, cash_rate, extra_invested=0):
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), cash_rate)
    if extra_invested:
        invested = copy.deepcopy(_account(doc, _CASH_ID))
        for key in ("nature", "interest_rate"):
            invested.pop(key)
        invested["id"] = "joint_brokerage"
        invested["balance"]["amount"] = extra_invested
        invested["acb"] = extra_invested
        doc["accounts"].append(invested)
    doc["assumptions"]["emergency_reserve"].update(
        {"held_in": _CASH_ID, "rate": reserve_rate, "target_months": 3})
    return doc


def test_reserve_in_a_cash_account_grows_at_the_reserve_rate(tmp_path):
    doc = _reserve_in_cash_doc(reserve_rate=0.01, cash_rate=0.03)
    cfg, results = _run(doc, tmp_path)
    assert cfg.account_non_reg_cash["reserve_host_balance"] == _OPENING_NONREG
    assert cfg.emergency_reserve_rate == 0.01
    state = SimState.initial(cfg)
    reserve = state.emergency_reserve_balance
    assert 0 < reserve < _OPENING_NONREG
    # The rest of the account is still entirely cash.
    assert state.non_reg_cash_share == 1.0
    assert state.non_reg_balance == pytest.approx(_OPENING_NONREG - reserve)
    # The carved sleeve compounds at the RESERVE rate, not the account's 3%, and pays
    # tax on that interest (#777).
    year = results[0]
    share = cfg.emergency_reserve_primary_share
    tax_rate = share * year.primary_marginal + (1 - share) * year.spouse_marginal
    assert year.emergency_reserve_balance == pytest.approx(
        reserve * (1 + 0.01 * (1 - tax_rate)))


def test_reserve_carved_from_cash_leaves_the_invested_share(tmp_path):
    doc = _reserve_in_cash_doc(reserve_rate=0.01, cash_rate=0.03,
                               extra_invested=100_000)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    state = SimState.initial(cfg)
    reserve = state.emergency_reserve_balance
    assert 0 < reserve < _OPENING_NONREG
    assert state.non_reg_cash_share == pytest.approx(
        (_OPENING_NONREG - reserve) / (_OPENING_NONREG + 100_000 - reserve))


def test_reserve_in_a_cash_account_is_capped_at_that_account(tmp_path):
    """The reserve is held in ONE account; it cannot borrow from the invested
    accounts of the same kind just because the engine pools them."""
    doc = _reserve_in_cash_doc(reserve_rate=0.01, cash_rate=0.03,
                               extra_invested=500_000)
    _account(doc, _CASH_ID)["balance"]["amount"] = 1_000
    _account(doc, _CASH_ID)["acb"] = 1_000
    doc["assumptions"]["emergency_reserve"]["target_months"] = 24
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    state = SimState.initial(cfg)
    assert state.emergency_reserve_balance == 1_000
    assert state.non_reg_cash_share == 0.0
    assert state.non_reg_balance == 500_000


def test_hand_built_cash_entry_larger_than_the_pot_is_refused():
    """A config whose cash balance exceeds the non_reg pot it is part of cannot
    have come from a contract; refuse it rather than compute a share above 1."""
    cfg = SimulationConfig(
        projection_years=1, investment_return=0.07, mortgage_balance=0,
        mortgage_rate=0.05, margin_available=0,
        family_members=[{'role': 'primary', 'gross_income': 100000,
                         'birth_year': 1990, 'rrsp_room_accumulated': 0,
                         'tfsa_room_accumulated': 0}],
        children=[],
        portfolio_data={'accounts': {'non_reg': {'balance': 10_000,
                                                 'cost_basis': 10_000}}},
        account_non_reg_cash={"balance": 20_000, "rate": 0.03, "all_cash": True})
    with pytest.raises(ValueError, match="non_reg_cash"):
        SimState.initial(cfg)


# ── refusals (DP#32), one per rule ───────────────────────────────────────────

def test_negative_interest_rate_is_refused(tmp_path):
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), -0.01)
    with pytest.raises(Exception, match="interest_rate|minimum"):
        _load(doc, tmp_path)


def test_interest_rate_without_cash_nature_is_refused(tmp_path):
    doc = _example_doc()
    _account(doc, _CASH_ID)["interest_rate"] = 0.03
    with pytest.raises(ContractAdaptationError, match="nature"):
        _load(doc, tmp_path)


def test_interest_rate_on_an_invested_account_is_refused(tmp_path):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    acc["nature"] = "invested"
    acc["interest_rate"] = 0.03
    with pytest.raises(ContractAdaptationError, match="nature"):
        _load(doc, tmp_path)


def test_cash_nature_without_interest_rate_is_refused(tmp_path):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    _as_savings(acc, 0.03)
    del acc["interest_rate"]
    with pytest.raises(ContractAdaptationError, match="interest_rate"):
        _load(doc, tmp_path)


def test_cash_nature_on_a_registered_account_is_refused(tmp_path):
    doc = _example_doc()
    acc = _account(doc, "p1_tfsa")
    acc["nature"] = "cash"
    acc["interest_rate"] = 0.03
    with pytest.raises(ContractAdaptationError, match="non_reg"):
        _load(doc, tmp_path)


def test_cash_nature_with_holdings_is_refused(tmp_path):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    acc["nature"] = "cash"
    acc["interest_rate"] = 0.03
    assert acc["holdings"], "fixture drift: the example account holds funds"
    with pytest.raises(ContractAdaptationError, match="holdings"):
        _load(doc, tmp_path)


@pytest.mark.parametrize("field,value", [("expected_return", 0.05), ("mer", 0.01)])
def test_cash_nature_with_a_portfolio_rate_field_is_refused(tmp_path, field, value):
    doc = _example_doc()
    acc = _account(doc, _CASH_ID)
    _as_savings(acc, 0.03)
    acc[field] = value
    with pytest.raises(ContractAdaptationError, match=field):
        _load(doc, tmp_path)


def test_reserve_held_in_an_invested_account_is_refused(tmp_path):
    doc = _example_doc()
    _account(doc, _CASH_ID)["nature"] = "invested"
    doc["assumptions"]["emergency_reserve"]["held_in"] = _CASH_ID
    with pytest.raises(ContractAdaptationError, match="held_in"):
        _load(doc, tmp_path)


def test_reserve_held_in_an_account_without_nature_still_works(tmp_path):
    """DP#13: the reserve's existing host (a TFSA with no declared nature) is
    accepted exactly as before."""
    doc = _example_doc()
    assert doc["assumptions"]["emergency_reserve"]["held_in"] == "p1_tfsa"
    assert "nature" not in _account(doc, "p1_tfsa")
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.emergency_reserve_held_in == "tfsa"


# ── each tranche of a mixed pot earns its own rate (review on #505) ──────────

def _mixed_pot_doc(*, invested_fields):
    """$50,000 of cash at 3% beside a $50,000 invested non_reg account."""
    doc = _example_doc()
    cash = _account(doc, _CASH_ID)
    _as_savings(cash, 0.03)
    cash["balance"]["amount"] = 50_000
    cash["acb"] = 50_000
    invested = copy.deepcopy(cash)
    for key in ("nature", "interest_rate"):
        invested.pop(key)
    invested["id"] = "joint_brokerage"
    invested.update(invested_fields)
    doc["accounts"].append(invested)
    return doc


def _grow_one_year(cfg, *, pot, atr):
    """Drive the real ``non_reg_growth`` rule once on ``pot`` dollars, with the
    cash share ``SimState.initial`` derives from ``cfg``."""
    from test_issue_291_non_reg_mer_expected_return import _ctx
    from rule_registry import RULES, YearWorkingState

    ws = YearWorkingState(year=0)
    ws.new_nonreg_bal = pot
    ws.non_reg_cash_share = SimState.initial(cfg).non_reg_cash_share
    ctx = _ctx(cfg, atr=atr)
    RULES['non_reg_growth'](ws, ctx)
    return ws, ctx


def test_cash_tranche_pays_no_fee_and_gets_no_override_of_the_invested_account(tmp_path):
    """The invested account declares expected_return 10% and mer 2%. The
    contract maps both as whole-pot terms: the override's extra return
    ``50,000 x (0.10 - 0.07)`` and the fee ``50,000 x 0.02`` are each divided
    by the whole $100,000 pot. So the rule's pot rate, ``atr + shift - mer +
    s x (cash - atr)``, gives each tranche its own rate:

    - cash:     50,000 x 0.03 x (1 - 0.40)                 =   900
    - invested: 50,000 x (0.062 + (0.10 - 0.07) - 0.02)   = 3,600

    If the cash dollars also carried the invested account's shift and fee,
    the cash tranche would earn 50,000 x (0.018 + 0.03 - 0.02) = 1,400 and
    the pot would grow by 5,000, not 4,500."""
    doc = _mixed_pot_doc(invested_fields={"expected_return": 0.10, "mer": 0.02})
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    # The mapping spreads both declarations over the whole pot, cash included.
    assert cfg.account_return_overrides["non_reg"] == {
        "override_balance": 50_000, "weighted_rate_sum": pytest.approx(5_000)}
    assert cfg.account_mer_drag["non_reg"]["mer_rate"] == pytest.approx(0.01)
    assert cfg.account_non_reg_cash == {"balance": 50_000, "rate": 0.03,
                                        "all_cash": False}

    ws, ctx = _grow_one_year(cfg, pot=100_000.0, atr=0.062)
    assert ws.non_reg_cash_share == 0.5
    assert ctx.investment_return == 0.07 and ctx.primary_marginal_rate == 0.40
    cash_tranche = 50_000 * 0.03 * (1 - 0.40)
    invested_tranche = 50_000 * (0.062 + (0.10 - 0.07) - 0.02)
    assert ws.new_nonreg_bal == pytest.approx(
        100_000 + cash_tranche + invested_tranche, rel=1e-12)
    assert ws.new_nonreg_bal == pytest.approx(104_500, rel=1e-12)


def test_all_cash_pot_has_no_fee_and_no_override(tmp_path):
    """A pot that is all cash carries no MER and no return override (the cash
    account refuses both), so it grows at exactly its after-tax interest."""
    doc = _example_doc()
    _as_savings(_account(doc, _CASH_ID), 0.03)
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert "non_reg" not in cfg.account_mer_drag
    assert "non_reg" not in cfg.account_return_overrides
    ws, _ = _grow_one_year(cfg, pot=100_000.0, atr=0.062)
    assert ws.non_reg_cash_share == 1.0
    assert ws.new_nonreg_bal == pytest.approx(100_000 * (1 + 0.03 * 0.60), rel=1e-12)
