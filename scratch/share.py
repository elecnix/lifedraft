"""Whose mortgage does the couple carry?  python share.py CHECKOUT"""
import copy, json, logging, os, sys, tempfile
root = os.path.abspath(sys.argv[1]); sys.path[:0] = [root, os.path.join(root, "tests")]
logging.disable(logging.WARNING)
import input_contract
from test_issue_899_nadult_accumulators import _add_accumulator_adult
print(input_contract.__file__)
base = _add_accumulator_adult(json.load(open(os.path.join(root, "examples/lifedraft/minimal-two-adult/input.json"))))
house = base["properties"][0]
loan = next(x for x in base["liabilities"] if x["kind"] == "mortgage")
shared = {"joint": [{"person": "p1", "pct": 0.1}, {"person": "ac", "pct": 0.9}]}
for name, owner in (("the child owns the flat and owes all of it", "ac"),
                    ("p1 has a 10% share of the flat and of its mortgage", shared)):
    doc = copy.deepcopy(base)
    doc["properties"].append({**copy.deepcopy(house), "id": "flat", "kind": "rental", "owner": owner,
                              "value": {"amount": 400000, "as_of": doc["as_of"]}, "acb": 400000,
                              "designated_principal_residence_years": []})
    doc["liabilities"] = [{**loan, "owner": owner, "collateral": "flat",
                           "balance": {"amount": 200000, "as_of": doc["as_of"]}}]
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "d.json"); json.dump(doc, open(path, "w"))
        try:
            cfg = input_contract.load_and_map(path)
            print(name, "| couple's mortgage:", cfg["property"].get("mortgage_balance"),
                  "| other properties:", [(k, v) for k, v in cfg.items() if "propert" in k and k != "property"],
                  cfg["property"].get("owned_properties"))
        except Exception as e: print(name, "|", type(e).__name__, str(e)[:400])
