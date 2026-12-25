"""Issue #865: a yearly rate that makes no sense is refused when the document is
loaded, with a message that names its field.

Every case starts from the shipped single-run household and goes through
``input_contract.load_and_map``, as a person's own file does. A swept value goes
through ``sweep.run_axis_sweep``.
"""

import json
from pathlib import Path

import pytest

import input_contract
import sweep
from contract_errors import ContractValidationError
from return_model import ReturnModel

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples" / "lifedraft" / "single-run-two-adult" / "input.json")
JUST_ABOVE_A_TOTAL_LOSS = -0.999999
A_TOTAL_LOSS = "is less than or equal to the minimum of -1"


def household() -> dict:
    """The shipped household, with a cottage that has yearly costs and a
    declared crash."""
    doc = json.loads(EXAMPLE.read_text())
    doc["properties"].append({
        "id": "cottage", "owner": doc["properties"][0]["owner"],
        "kind": "recreational",
        "value": {"amount": 100_000, "as_of": doc["as_of"]}, "acb": 100_000,
        "designated_principal_residence_years": [],
        "carrying_costs": {"fraction_of_value": 0.01}})
    return doc


DOC = household()
ACCOUNT = next(i for i, a in enumerate(DOC["accounts"]) if a["kind"] == "non_reg")
COTTAGE = len(DOC["properties"]) - 1
MORTGAGE = next(i for i, l in enumerate(DOC["liabilities"]) if l["kind"] == "mortgage")
APPRECIATION = f"properties/{COTTAGE}/appreciation_rate"
YEARLY_COSTS = f"properties/{COTTAGE}/carrying_costs/fraction_of_value"
EXPECTED_RETURN = f"accounts/{ACCOUNT}/expected_return"
MER = f"accounts/{ACCOUNT}/mer"
FEE = f"accounts/{ACCOUNT}/management_fee"
CRASH = "assumptions/return_model/crash_pct"

# Growth and returns that had no limit, then the ones that share `$defs/rate`.
NEW_GROWTH = [APPRECIATION, EXPECTED_RETURN]
SHARED_RATE = ["assumptions/return_model/rate", "assumptions/salary_growth",
               "assumptions/inflation", "assumptions/default_non_reg_yield",
               f"liabilities/{MORTGAGE}/rate"]


def load_with(field: str, value, tmp_path: Path) -> dict:
    """Load the household with one field changed."""
    doc = household()
    if field == CRASH:
        doc["assumptions"]["return_model"] = {
            "type": "stressed", "baseline_rate": 0.06, "crash_year": 2,
            "crash_pct": 0.4, "recovery_years": 3}
    *parents, leaf = field.split("/")
    node = doc
    for key in parents:
        node = node[int(key) if isinstance(node, list) else key]
    node[leaf] = value
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    return input_contract.load_and_map(str(path))


REFUSED = (
    [(field, -1, A_TOTAL_LOSS) for field in NEW_GROWTH + SHARED_RATE]
    + [(field, 1.000001, "is greater than the maximum of 1") for field in NEW_GROWTH]
    + [(field, value, message) for field in (MER, FEE) for value, message in (
        (-0.000001, "is less than the minimum of 0"),
        (0.100001, "is greater than the maximum of 0.1"))]
    + [(YEARLY_COSTS, -0.000001, "is less than the minimum of 0"),
       (YEARLY_COSTS, 0.250001, "is greater than the maximum of 0.25"),
       (CRASH, 1, "is greater than or equal to the maximum of 1")])


@pytest.mark.parametrize("field, value, message", REFUSED)
def test_the_first_value_outside_the_range_is_refused(field, value, message, tmp_path):
    with pytest.raises(ContractValidationError) as refusal:
        load_with(field, value, tmp_path)
    assert f"- {field}: {value} {message}" in str(refusal.value)


ACCEPTED = (
    [(field, value) for field in NEW_GROWTH + SHARED_RATE
     for value in (JUST_ABOVE_A_TOTAL_LOSS, 1)]
    + [(field, value) for field in (MER, FEE) for value in (0, 0.1)]
    + [(YEARLY_COSTS, 0), (YEARLY_COSTS, 0.25), (CRASH, 0), (CRASH, 0.999999)])


@pytest.mark.parametrize("field, value", ACCEPTED)
def test_the_last_value_inside_the_range_loads(field, value, tmp_path):
    load_with(field, value, tmp_path)


@pytest.mark.parametrize("field", [
    *NEW_GROWTH, MER, FEE, YEARLY_COSTS, "assumptions/default_non_reg_yield"])
def test_a_field_left_unknown_still_loads(field, tmp_path):
    load_with(field, None, tmp_path)


@pytest.mark.parametrize("field, value, reason", [
    ("assumptions/default_non_reg_yield", 1.5, "1.5 is greater than the maximum of 1"),
    ("assumptions/default_non_reg_yield", "6%", "'6%' is not of type 'number', 'null'"),
    (f"properties/{COTTAGE}/carrying_costs", {"fraction": 0.01},
     "Additional properties are not allowed ('fraction' was unexpected)")])
def test_an_optional_field_is_refused_with_its_reason(field, value, reason, tmp_path):
    """They were refused before, but the message only said "is not valid under
    any of the given schemas"."""
    with pytest.raises(ContractValidationError) as refusal:
        load_with(field, value, tmp_path)
    assert f"- {field}: {reason}" in str(refusal.value)


def test_every_wrong_value_of_an_optional_block_is_named(tmp_path):
    with pytest.raises(ContractValidationError) as refusal:
        load_with(f"properties/{COTTAGE}/carrying_costs",
                  {"annual_amount": "a lot", "fraction_of_value": 1.5}, tmp_path)
    block = f"- properties/{COTTAGE}/carrying_costs"
    assert f"{block}/annual_amount: 'a lot' is not of type 'number', 'null'" in str(refusal.value)
    assert f"{block}/fraction_of_value: 1.5 is greater than the maximum of 0.25" in str(refusal.value)


def test_a_field_with_two_real_forms_doesnt_name_only_one(tmp_path):
    """An owner is one person or a joint share. A value that is neither keeps
    the message that covers both."""
    with pytest.raises(ContractValidationError) as refusal:
        load_with(f"accounts/{ACCOUNT}/owner", 7, tmp_path)
    assert (f"- accounts/{ACCOUNT}/owner: 7 is not valid under any of the given schemas"
            in str(refusal.value))


@pytest.mark.parametrize("fall", [1, 1.5, -0.4])
def test_a_return_model_built_directly_refuses_the_same_crash(fall):
    with pytest.raises(ValueError, match="crash_pct"):
        ReturnModel(type="stressed", rate=0.06, crash_year=2, crash_pct=fall,
                    recovery_years=3)


def test_a_swept_value_outside_the_range_is_refused(monkeypatch):
    """Each value of a sweep goes through the loader, so none reaches the engine."""
    doc = household()
    doc["accounts"][ACCOUNT]["mer"] = 0.01
    monkeypatch.setattr(sweep, "_anchor_identity", lambda doc, objective: None)
    monkeypatch.setattr(sweep, "run_optimization", lambda *args, **kwargs: pytest.fail(
        "the swept value reached the optimizer"))
    with pytest.raises(ContractValidationError, match=f"{MER}: 1.5 is greater"):
        sweep.run_axis_sweep(doc, f"accounts.{ACCOUNT}.mer", [1.5])
