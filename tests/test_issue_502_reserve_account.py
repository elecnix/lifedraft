#!/usr/bin/env python3
"""Issue #502: the emergency reserve is validated against the account it names.

``assumptions.emergency_reserve.held_in`` names an ACCOUNT ID. The schema can
only check that the value is a well-formed ``account_id``; whether that id
actually names one of the accounts this document declares, and whether that
account is one the engine can carve a cash sleeve out of, is a cross-field
question that only the mapping layer can answer -- and for a long time it did
not answer it.

Two declarations are incoherent and are refused here, at load time, where the
declaration is visible (DP#32):

- an id that names NO declared account (a typo, or an account the household
  forgot to list). The engine has no balance to carve from, so the reserve
  cannot exist; treating it as a reserve of zero would hide the typo.
- an id that names an account of a KIND the engine holds no reserve pot for
  (``resp``, ``lira``, ``lif``, ``lsif``, ``spousal_rrsp``, ...). Before this
  check the document loaded clean and the failure surfaced only inside
  ``SimState.initial`` -- and only when the declared target happened to size a
  reserve above $0, so a ``target_months: 0`` declaration was silently
  meaningless forever.

Every refusal names the account the document declared, the accounts that DO
exist (with their kinds, so a reader can pick one of a usable kind), and the
kinds a reserve can be held in.

All data is the shipped synthetic example contract or fabricated round numbers
(DP#4/DP#15).
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest

import contract_assumptions
import input_contract as ic
import simulation_state
from _example_doc import minimal_example
from contract_errors import ContractAdaptationError
from simulation_config import SimulationConfig


def _doc():
    """The shipped example, trimmed to the two-generation sub-family the
    adapter maps (its reserve is declared ``held_in: p1_tfsa``)."""
    return minimal_example()


def _account(doc, account_id):
    (acc,) = [a for a in doc["accounts"] if a["id"] == account_id]
    return acc


def _load(doc, tmp_path):
    """The ONE loading boundary: write the document and read it back through
    ``input_contract.load_and_map`` (schema validation + mapping)."""
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(doc))
    return ic.load_and_map(str(path))


def _reserve(doc):
    return doc["assumptions"]["emergency_reserve"]


# ── an id that names no declared account ─────────────────────────────────────

def test_a_reserve_in_an_account_that_does_not_exist_is_refused(tmp_path):
    doc = _doc()
    _reserve(doc)["held_in"] = "p1_savings_i_never_declared"

    with pytest.raises(ContractAdaptationError) as exc:
        _load(doc, tmp_path)

    msg = str(exc.value)
    assert "assumptions.emergency_reserve.held_in" in msg
    assert "p1_savings_i_never_declared" in msg
    # The refusal says which accounts DO exist, so the typo is fixable from
    # the message alone.
    for declared in ("p1_tfsa", "p2_lira", "family_resp"):
        assert declared in msg


# ── an id that names an account of a kind the engine cannot host ─────────────

@pytest.mark.parametrize("account_id,kind", [
    ("family_resp", "resp"),
    ("p2_lira", "lira"),
    ("spousal_rrsp_p2", "spousal_rrsp"),
    ("p1_lsif", "lsif"),
])
def test_a_reserve_in_an_account_of_the_wrong_kind_is_refused(
        tmp_path, account_id, kind):
    doc = _doc()
    _reserve(doc)["held_in"] = account_id
    assert _account(doc, account_id)["kind"] == kind, "fixture drift"

    with pytest.raises(ContractAdaptationError) as exc:
        _load(doc, tmp_path)

    msg = str(exc.value)
    assert "assumptions.emergency_reserve.held_in" in msg
    # The account the document declared, and the kind that disqualifies it.
    assert account_id in msg
    assert kind in msg
    # The kinds a reserve CAN be held in, and the accounts that exist.
    for host_kind in ("rrsp", "tfsa", "fhsa", "non_reg"):
        assert host_kind in msg
    assert "p1_tfsa" in msg


def test_a_zero_month_reserve_in_the_wrong_kind_is_refused_at_load(tmp_path):
    """The trap this check closes: the engine only resolved ``held_in`` when
    the declared target sized a reserve ABOVE $0, so a ``target_months: 0``
    declaration pointed at an unusable account loaded and stayed silently
    meaningless for the whole run. The declaration is incoherent either way,
    and the load refuses it."""
    doc = _doc()
    _reserve(doc)["target_months"] = 0
    _reserve(doc)["held_in"] = "family_resp"

    with pytest.raises(ContractAdaptationError, match="held_in"):
        _load(doc, tmp_path)


# ── the declarations that DO load ────────────────────────────────────────────

@pytest.mark.parametrize("account_id,resolved_kind", [
    ("p1_tfsa", "tfsa"),
    ("p2_tfsa", "tfsa_spouse"),   # #643: the spouse's TFSA is its own pot
    ("p1_rrsp", "rrsp"),
    ("p2_fhsa", "fhsa_spouse"),   # #602: and so are their RRSP and FHSA
    ("joint_nonreg", "non_reg"),
])
def test_a_reserve_in_a_hostable_account_still_loads(
        tmp_path, account_id, resolved_kind):
    """The valid case the check must not block: every account kind the engine
    holds a reserve pot for keeps loading, and resolves to the internal kind
    the carve-out reads."""
    doc = _doc()
    _reserve(doc)["held_in"] = account_id

    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    assert cfg.emergency_reserve_held_in == resolved_kind


def test_the_contracts_host_kinds_are_exactly_the_engines():
    """The allowlist at the mapping boundary and the engine's carve-out map
    are two statements of one fact, kept in two layers (the contract layer
    may not import the simulation layer -- DP#25). They must not drift: a kind
    the contract admits but the engine cannot carve would crash inside
    ``SimState.initial``, and a host kind the contract refuses would make a
    working declaration unreachable."""
    # 'tfsa_spouse' is not a document kind -- it is the internal name #643
    # gives the spouse's TFSA pot once the account's owner is resolved. The
    # RRSP and the FHSA have one too (#602).
    engine_kinds = simulation_state._RESERVE_HOST_KINDS - {
        "tfsa_spouse", "rrsp_spouse", "fhsa_spouse"}
    assert contract_assumptions._RESERVE_HOST_ACCOUNT_KINDS == engine_kinds
