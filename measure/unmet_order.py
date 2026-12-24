"""Run from the root of a checkout, with no argument. The order each command
gives to plans that run out of money (#685): one line per plan, in rank order,
with its score and unmet spending. It writes only to a temporary folder."""
import contextlib
import io
import json
import logging
import os
import re
import sys
import tempfile

logging.disable(50)
sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "tests")]
import optimize
import output_paths
import simulate
import test_compare_scenarios_ranking as T

folder = tempfile.mkdtemp()
output_paths.CACHE_DIR = folder
simulate.run_monte_carlo = lambda *args, **options: None


def rows(command, doc, *flags):
    source, report = os.path.join(folder, "input.json"), os.path.join(folder, "report.json")
    with open(source, "w") as f:
        json.dump(doc, f)
    sys.argv = [command.__name__, "--input", source, "--json", report, *flags]
    with contextlib.redirect_stdout(io.StringIO()):
        command.main()
    with open(report) as f:
        found = json.load(f)
    return found["scenarios"] if "scenarios" in found else found["results"]


def show(title, plans):
    short = [p for p in plans if p["exhausted"]]
    print(f"== {title}: {len(plans)} plans, {len(short)} run out")
    for rank, p in enumerate(plans[:40], 1):
        name = p["label"] if p.get("label") else p["strategy"]
        print(f"  {rank:>2} {'out ' if p['exhausted'] else 'ok  '} score {p['objective_score']:>16,.2f}"
              f" unmet {p['drawdown_shortfall']['total_unmet']:>12,.0f}  {name[-100:]}")
    found = sum(a["objective_score"] > b["objective_score"]
                and a["drawdown_shortfall"]["total_unmet"] > b["drawdown_shortfall"]["total_unmet"]
                for a in short for b in short)
    print(f"  pairs where the better score leaves more unpaid: {found}")


blocks = re.findall(r"^```json\n(.*?)^```", open("docs/TUTORIAL.md", encoding="utf-8").read(),
                    re.S | re.M)
tutorial = [d for d in map(json.loads, blocks) if isinstance(d, dict)]
for number, doc in enumerate(tutorial, 1):
    show(f"tutorial {number}, optimize.py", rows(optimize, doc))
for name in ("_SHORT_WINNER", "_SHORT_AMONG_FUNDED", "_ALL_RUINED"):
    doc = T._doc(**getattr(T, name))
    show(f"{name}, compare-scenarios", rows(simulate, doc, "--top-n", "400"))
    show(f"{name}, optimize.py", rows(optimize, doc))
print("done")
