"""Issue #559: the RESP refusal cited a limitation the engine no longer has.

``registered_contributions[]`` refuses an account of kind ``resp`` for a
reason that still holds: a family RESP cannot be attributed to one
beneficiary through that field (the even split across every RESP child is
#549's territory). The refusal used to print a SECOND reason -- that the RESP
was not yet in terminal wealth or the estate -- which ``#489`` (``2ca3e74``)
falsified when it priced the terminal RESP in the after-tax estate.

Nothing in the engine can fail on that sentence: the refusal is raised either
way, and no arithmetic depends on the text. What IS checkable is that the
reason printed is the reason that holds, and that the falsified one is gone --
from the refusal and from the module docstring that quoted it. This test greps
those two places. It cannot stop a NEW stale claim being written; see the PR
body for what does.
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
            'date': '2027-01-01', 'amount': 2500,
            'deduction_timing': 'contribution_year'}],
        'accounts': [{'id': 'fam_resp', 'kind': 'resp', 'owner': 'p1'}],
    }
    with pytest.raises(ContractAdaptationError) as refused:
        map_registered_contributions(doc, 'p1', 'p2', None)
    return str(refused.value)


def test_the_resp_refusal_keeps_the_reason_that_holds():
    """The even split is why the field cannot express a per-child amount."""
    msg = _family_resp_refusal()
    assert 'evenly' in msg
    assert 'beneficiar' in msg


def test_the_resp_refusal_does_not_claim_the_resp_is_outside_terminal_wealth():
    msg = _family_resp_refusal()
    assert not STALE_RESP_ABSENCE.search(msg), msg


def test_the_module_docstring_does_not_restate_the_falsified_claim():
    """The docstring carried the same clause; it must not keep it alive."""
    doc = contract_contributions.__doc__ or ''
    assert not STALE_RESP_ABSENCE.search(doc), doc
