"""Issue #559: the RESP refusal must not cite the terminal-wealth limitation.

Issue #489 priced the terminal RESP in the after-tax estate, so the old
"outside terminal wealth" reason was false. Issue #549 then made a RESP arm
bookable when it names a beneficiary, and kept a loud refusal for the case
that remains ambiguous: a family RESP amount with no named child. This test
keeps #559's check that the falsified claim is gone from both the refusal and
the module docstring, and pins the reason that still holds -- the split across
the plan's beneficiaries. It cannot stop a NEW stale claim being written.
"""

import re

import pytest

import contract_contributions
from contract_contributions import map_registered_contributions
from contract_errors import ContractAdaptationError

#: Phrases that tell the reader the terminal RESP is outside the household's
#: wealth. #489 priced it in the estate (``countries/canada/estate.py``,
#: ``objective.compute_net_benefit``), so every one of them is false.
STALE_RESP_ABSENCE = re.compile(
    r"not\s+yet\s+in\s+terminal\s+wealth"
    r"|not\s+in\s+terminal\s+wealth"
    r"|outside\s+terminal\s+wealth"
    r"|absent\s+from\s+terminal\s+wealth",
    re.IGNORECASE,
)


def _family_resp_refusal() -> str:
    """The refusal message for a one-off contribution into a family RESP."""
    doc = {
        'as_of': '2026-07-01',
        'registered_contributions': [{
            'id': 'c', 'contributor': 'p1', 'account': 'fam_resp',
            'date': '2027-01-01', 'amount': 2500, 'source': 'external'}],
        'accounts': [{'id': 'fam_resp', 'kind': 'resp', 'owner': 'p1'}],
    }
    with pytest.raises(ContractAdaptationError) as refused:
        map_registered_contributions(doc, 'p1', 'p2', None)
    return str(refused.value)


def test_the_resp_refusal_keeps_the_reason_that_holds():
    """The pooled split is why an unnamed amount cannot be attributed."""
    msg = _family_resp_refusal()
    assert 'split across' in msg
    assert 'beneficiar' in msg


def test_the_resp_refusal_does_not_claim_the_resp_is_outside_terminal_wealth():
    msg = _family_resp_refusal()
    assert not STALE_RESP_ABSENCE.search(msg), msg


def test_the_module_docstring_does_not_restate_the_falsified_claim():
    """The docstring carried the same clause; it must not keep it alive."""
    doc = contract_contributions.__doc__ or ''
    assert not STALE_RESP_ABSENCE.search(doc), doc
