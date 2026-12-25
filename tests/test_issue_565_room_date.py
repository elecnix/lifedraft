"""Issue #565: declared contribution room must not silently go stale.

The public seams are the contract loader and the human-readable fidelity
outputs. A stale room is refused unless its room-level JSON Pointer is named
in the document's provenance sidecar; an explicitly stale room remains usable,
but every report names both dates.
"""

import json
from pathlib import Path

import pytest

import input_contract
import model_fidelity
from contract_errors import ContractValidationError
from output_plugins import HtmlReport, JsonReport, TextReport

EXAMPLE = Path(__file__).parent.parent / "examples/lifedraft/minimal-two-adult/input.json"
ROOM_POINTER = "/people/0/room/tfsa"


def _document(room_date, *, named):
    doc = json.loads(EXAMPLE.read_text())
    doc["people"][0]["room"]["tfsa"]["as_of"] = room_date
    provenance = doc.setdefault("provenance", {})

    # Isolate the target: the other dated rooms are explicitly acknowledged,
    # exactly as the contract requires once this rule exists.
    for index, person in enumerate(doc["people"]):
        for kind, room in person["room"].items():
            if room is not None and room["as_of"] < doc["as_of"]:
                pointer = f"/people/{index}/room/{kind}"
                provenance[pointer] = {
                    "confidence": "measured",
                    "source": "https://example.invalid/contribution-room-statement",
                    "as_of": room["as_of"],
                }
    if not named:
        provenance.pop(ROOM_POINTER, None)
    return doc


def test_unnamed_stale_room_is_refused_with_its_path_and_both_dates():
    doc = _document("2026-01-01", named=False)

    with pytest.raises(ContractValidationError) as caught:
        input_contract.to_internal_config(doc)

    message = str(caught.value)
    assert ROOM_POINTER in message
    assert "2026-01-01" in message
    assert doc["as_of"] in message


def test_named_stale_room_is_accepted_and_disclosed_on_every_report_surface():
    doc = _document("2026-01-01", named=True)
    cfg = input_contract.to_internal_config(doc)
    results = [{
        "label": "base", "strategy": "base", "net_benefit": 0.0,
        "objective_score": 0.0,
        "cash_out": 0.0, "ltv": 0.0, "future_value": 0.0,
        "total_debt": 0.0, "readvanceable_mortgage": False,
        "deduct_later": False,
    }]

    reports = [TextReport(results, cfg), JsonReport(results, cfg), HtmlReport(results, cfg)]
    for report in reports:
        rendered = report.render()
        assert ROOM_POINTER in rendered
        assert "2026-01-01" in rendered
        assert doc["as_of"] in rendered

    fidelity = model_fidelity.to_dict(cfg)
    stale = next(a for a in fidelity["approximations"]
                 if a["id"] == "stale_contribution_room")
    assert stale["direction"] == "unknown"


@pytest.mark.parametrize("room_date", ["2026-07-12", "2026-08-01"])
def test_current_or_newer_room_needs_no_staleness_declaration(room_date):
    doc = _document(room_date, named=False)
    doc["provenance"].pop(ROOM_POINTER, None)

    cfg = input_contract.to_internal_config(doc)

    recorded = [r for r in model_fidelity.stale_contribution_rooms(cfg)
                if r["pointer"] == ROOM_POINTER]
    assert recorded == []
    rendered = "\n".join(model_fidelity.render_text(cfg))
    assert ROOM_POINTER not in rendered
