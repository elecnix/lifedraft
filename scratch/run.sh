#!/bin/bash
# From the root of this checkout, with the venv's python first on PATH:
#   bash scratch/run.sh "$TMPDIR/595r2"
set -u
R=$PWD; O=$1; case $O in /*) ;; *) echo "give an absolute folder"; exit 2;; esac
mkdir -p "$O/home" "$O/base" "$O/mut" "$O/main"; export HOME=$O/home PYTHONDONTWRITEBYTECODE=1 OPTIMIZE_WORKERS=2 O
T=tests/test_issue_595_no_home.py
echo "== 0. main at 178e04e: one adult, then the new tests (all but a few must fail)"
git archive 178e04e5723362cd97bd0f25a558c5888a96eb07 | tar -x -C "$O/main"; cp $T "$O/main/tests/"; cp scratch/alone.py "$O/main/"
( cd "$O/main"; export PYTHONPATH=$PWD; python alone.py "$O/alone.json"; python simulate.py --input "$O/alone.json" --csv "$O/alone.csv" > "$O/alone.out" 2>&1; echo "exit $?"; tail -4 "$O/alone.out"
  python -m pytest -q -p no:cacheprovider -n 2 $T 2>&1 | grep -E "^(E  |FAILED|ERROR|[0-9]+ )" | cut -c1-220 )
export PYTHONPATH=$R
echo "== 1. the branch"
python -m pytest -q -p no:cacheprovider -n 2 --dist worksteal $T 2>&1 | tail -60
python simulate.py --input "$O/alone.json" --csv "$O/alone2.csv" > "$O/alone2.out" 2>&1; echo "one adult: exit $?"
echo "== 2. landlord with a structure option through optimize.py: finishes, or gives a reason without '80% of \$0'"
python -c "import sys,json; sys.path.insert(0,'tests'); import test_issue_595_no_home as N; json.dump(N._landlord(), open('$O/landlord.json','w'))"
python optimize.py --input "$O/landlord.json" > "$O/landlord.out" 2>&1; echo "exit $?"; tail -4 "$O/landlord.out"; grep -n 'of \$0' "$O/landlord.out" | cut -c1-300
echo "== 3. one adult and a grown child: must still stop on #664 (KeyError in the engine)"
python - "$O" <<'P'
import json, sys
d = json.load(open(sys.argv[1] + "/alone.json")); full = json.load(open("examples/lifedraft/minimal-two-adult/input.json"))
p1, = (p for p in d["people"] if p["id"] == "p1"); p2, = (p for p in full["people"] if p["id"] == "p2")
p2["relationships"] = []; p2["birth_date"] = "2004-05-05"
p1["relationships"].append({"type": "parent_of", "person": "p2", "from": None, "to": None}); d["people"].append(p2)
json.dump(d, open(sys.argv[1] + "/child.json", "w"))
P
python simulate.py --input "$O/child.json" --csv "$O/child.csv" > "$O/child.out" 2>&1; echo "exit $?"; tail -3 "$O/child.out"
mkdir -p "$O/base_main"; git archive cbc8b2dfeee6e22e5988c188ef0ec152c582b516 | tar -x -C "$O/base_main"
echo "== 4. households with a home, main against the branch"
for i in 0 1; do D=$([ $i = 0 ] && echo "$O/base_main" || echo "$R"); mkdir -p "$O/s$i"; for f in "" "--optimize --sensitivity --mortgage-sensitivity"; do n=$([ -z "$f" ] && echo grid || echo opt)
  (cd "$D"; PYTHONPATH=$D python -c "import json,sys; d=json.load(open('examples/lifedraft/minimal-two-adult/input.json')); d['decisions']['horizon']['until_age']=50; json.dump(d,open('$O/two.json','w'))"
   PYTHONPATH=$D python simulate.py --input "$O/two.json" --csv "$O/s$i/$n.csv" --json "$O/s$i/$n.json" --html "$O/s$i/$n.html" $f 2>/dev/null > "$O/s$i/$n.txt"; echo "s$i $n exit $?"; cd "$O/s$i"; sed -i -E "s/0x[0-9a-f]{6,}/0xADDR/g; s#$O/s$i##g" $n*); done; done
diff -rq "$O/s0" "$O/s1" && echo "identical: $(ls "$O/s0" | wc -l) files"
echo "== 5. wider tests"
python -m pytest -q -p no:cacheprovider -n 2 --dist worksteal $(grep -lE "simulate|output_plugins|HtmlReport|structure_options|collateral" tests/test_*.py | grep -v 595_no) tests/architecture 2>&1 | tail -30
echo "== 6. mutations: each must make $T fail"
git archive HEAD | tar -x -C "$O/base"; python scratch/mutate.py "$O/base" "$O/mut"
one() { cd "$O/mut/$1" && PYTHONPATH=$PWD python -m pytest -q -x -p no:cacheprovider tests/test_issue_595_no_home.py > "$O/$1.txt" 2>&1; r=$?; echo "$1 $([ $r -eq 1 ] && echo caught || echo "SURVIVED OR BROKEN, exit $r") $(tail -1 "$O/$1.txt")"; }
export -f one
ls "$O/mut" | xargs -P2 -I{} bash -c 'one {}'
