"""#664's household: one adult, no spouse, and an adult child with their own accounts."""
import json, os, re, sys
sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "tests"), os.path.dirname(os.path.abspath(__file__))]
from alone_fn import alone
from test_issue_899_nadult_accumulators import (
    _add_accumulator_adult, _load_example, _two_generation_subset)
full = _add_accumulator_adult(_two_generation_subset(_load_example()))
doc = alone(full)
ids = lambda d: set(re.findall(r'"id": "([^"]+)"', json.dumps(d)))
gone = ids(full) - ids(doc)
def walk(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items(): walk(item, f"{path}/{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value): walk(item, f"{path}/{i}")
    elif isinstance(value, str) and value in gone: print("DANGLING", path, value)
walk(doc)
print("people", [p["id"] for p in doc["people"]], "accounts", [a["id"] for a in doc["accounts"]],
      "properties", [p["id"] for p in doc["properties"]], "gone", sorted(gone))
json.dump(doc, open(sys.argv[1], "w"))
