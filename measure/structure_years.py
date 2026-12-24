"""Run from the root of a checkout of main. What does the yearly simulation do
with the 350,000 already drawn, once a structure option has removed the line?
Same household as structures.py; every run goes through the real engine. It
writes no file."""
import copy
import json
import logging
import os
import sys

logging.disable(50)
sys.path.insert(0, os.getcwd())
import input_contract
import simulate
from property_structure import apply_structure_overlay
from scenario_overlay import ScenarioOverlay

doc = json.load(open("examples/lifedraft/minimal-two-adult/input.json"))
debts = {x["kind"]: x for x in doc["liabilities"]}
debts["mortgage"]["balance"]["amount"] = 100_000
debts["heloc"]["limit"] = 400_000
debts["heloc"]["balance"]["amount"] = 350_000
del doc["decisions"]["mortgage"]["structure_options"]
cfg = input_contract.to_internal_config(doc)
rate = cfg["property"]["heloc_rate"]
print("declared: mortgage rate", cfg["property"]["mortgage_rate"], "line rate", rate)


def split(readvance):
    return {"id": "s", "label": "s", "revolving_share": 0.0, "readvanceable": readvance,
            "revolving_rate": rate if readvance else None,
            "revolving_rate_type": "variable" if readvance else None}


KEYS = ("heloc_rate", "heloc_balance", "heloc_interest_charged", "heloc_interest_serviced",
        "heloc_interest_capitalized", "heloc_interest_unfunded", "mortgage_balance", "total_debt")
for name, structure in (("no structure", None), ("0% line, readvance", split(True)),
                        ("0% line, no readvance", split(False))):
    run = copy.deepcopy(cfg)
    if structure is not None:
        run["property"] = apply_structure_overlay(run["property"], structure)
    prop = run["property"]
    print(f"== {name}: line rate key {prop.get('heloc_rate')}, room key {prop.get('margin_available')}, "
          f"drawn {prop.get('heloc_opening_balance')}")
    try:
        row = simulate.evaluate_overlay(run, ScenarioOverlay(
            label=name, mortgage_rate=prop["mortgage_rate"], use_readvanceable=False))
    except Exception as error:  # a refusal is an answer too
        print("  stopped:", type(error).__name__, str(error)[:400])
        continue
    years = row["year_by_year"]
    for year in years[:4] + years[-1:]:
        print("  year", year.get("year"), {k: (round(year[k], 4) if k == "heloc_rate" else round(year[k]))
                                           for k in KEYS if year.get(k) is not None})
    print("  interest charged over", len(years), "years:", round(sum(y["heloc_interest_charged"] for y in years)),
          "| net benefit", round(row["net_benefit"]))
