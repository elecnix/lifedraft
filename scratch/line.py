"""#656: a renter's line on a rental, through the loader. python scratch/line.py CHECKOUT"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.abspath(sys.argv[1]))
import input_contract
doc = json.load(open(os.path.join(sys.argv[1], "examples/lifedraft/minimal-two-adult/input.json")))
house = doc["properties"][0]
line = next(x for x in doc["liabilities"] if x["kind"] == "heloc")
doc["properties"] = [{**house, "id": "rental", "kind": "rental", "acb": 400000,
                      "designated_principal_residence_years": []}]
doc["liabilities"] = [{**line, "collateral": "rental"}]
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "heloc.json"); json.dump(doc, open(path, "w"))
    print(input_contract.__file__)
    try: input_contract.load_and_map(path); print("loaded")
    except Exception as e: print(type(e).__name__, e)
