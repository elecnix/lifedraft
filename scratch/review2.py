"""Round 2 runs for 2723282. From a clean checkout of that sha, with its venv:
   python run.py CHECKOUT OUTDIR      (writes only under OUTDIR)"""
import copy, json, os, pathlib, re, shutil, subprocess, sys
root, out = (pathlib.Path(p).resolve() for p in sys.argv[1:3])
(out / "home").mkdir(parents=True, exist_ok=True)
sys.path[:0] = [str(root), str(root / "tests")]
os.chdir(root)
import test_issue_595_no_home as N
from test_issue_899_nadult_accumulators import _add_accumulator_adult
env = {**os.environ, "HOME": str(out / "home"), "PYTHONDONTWRITEBYTECODE": "1"}
sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
print("sha", sha, "module", N.simulate.__file__)

def sim(name, doc):
    src = out / f"{name}.json"; src.write_text(json.dumps(doc))
    p = subprocess.run([sys.executable, str(root / "simulate.py"), "--input", str(src),
                        "--csv", str(out / f"{name}.csv"), "--json", str(out / f"{name}.r.json"),
                        "--html", str(out / f"{name}.html")],
                       cwd=out, env={**env, "PYTHONPATH": str(root)}, capture_output=True, text=True)
    print(f"== {name}: exit {p.returncode}")
    print("\n".join(l for l in p.stdout.splitlines() if re.search(r"Home: |House: |New loan|^  1  ", l)))
    print("\n".join(l for l in p.stderr.splitlines() if re.search(r"Error", l))[-600:])

# R1: a couple who rents; their grown child owns a mortgaged flat.
child = _add_accumulator_adult(N._household(home=False))
sim("R1_child_without_flat", child)
flat = _add_accumulator_adult(N._landlord()); del flat["decisions"]["mortgage"]["structure_options"]
flat["properties"][0]["owner"] = "ac"
for debt in flat["liabilities"]:
    if debt["kind"] == "mortgage": debt["owner"] = "ac"
sim("R1_child_with_mortgaged_flat", flat)
# R3: a paid-off mortgage left in a renter's document.
paid = N._household(home=False, mortgage=True)
for debt in paid["liabilities"]:
    if debt["kind"] == "mortgage": debt["balance"]["amount"] = 0
sim("R3_paid_off_mortgage", paid)
# R4: a cash-out with no declared rate must print the notice.
norate = N._household(); norate["decisions"]["mortgage"]["renewal_options"] = []
sim("R4_cash_out_without_a_rate", norate)
# R2: does the #595 test file notice the notice's own condition?
line = '        borrows = args.optimize or any(plan["cash_out"] > 0 for plan in anchors["refinance"])\n'
for name, new in {"R2a_borrows_always_true": "        borrows = True\n",
                  "R2b_borrows_only_with_optimize": "        borrows = args.optimize\n"}.items():
    tree = out / name
    shutil.copytree(root, tree, ignore=shutil.ignore_patterns(".venv", ".git"))
    text = (tree / "simulate.py").read_text(); assert text.count(line) == 1
    (tree / "simulate.py").write_text(text.replace(line, new))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "--basetemp", str(out / f"{name}.tmp"), "tests/test_issue_595_no_home.py"],
                       cwd=tree, env={**env, "PYTHONPATH": str(tree)}, capture_output=True, text=True)
    print(f"== {name}: exit {p.returncode} {p.stdout.strip().splitlines()[-1]}")
