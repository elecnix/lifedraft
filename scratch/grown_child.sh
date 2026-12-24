#!/bin/bash
# bash scratch/grown_child.sh "$TMPDIR/595child"   (venv's python first on PATH)
# On the branch, compare-scenarios must stop with KeyError: 'ac' (#664).
set -u
R=$PWD; O=$1; case $O in /*) ;; *) echo "give an absolute folder"; exit 2;; esac
mkdir -p "$O/home" "$O/main"; export HOME=$O/home PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=$R; python scratch/grown_child.py "$O/child.json" || exit 1
git archive 178e04e5723362cd97bd0f25a558c5888a96eb07 | tar -x -C "$O/main"
for side in main branch; do
  D=$([ $side = main ] && echo "$O/main" || echo "$R"); cd "$D"; export PYTHONPATH=$D
  echo "== $side: compare-scenarios"; python simulate.py --input "$O/child.json" --csv "$O/$side.csv" > "$O/$side.out" 2>&1; echo "exit $?"; tail -6 "$O/$side.out"
done
cd "$R"; export PYTHONPATH=$R; echo "== branch: roles, and the engine alone"
python - "$O/child.json" <<'P'
import sys, input_contract as ic
from simulation import FamilySimulation
from simulation_config import SimulationConfig
cfg = ic.load_and_map(sys.argv[1])
print([m["role"] for m in cfg["family"]["members"]])
try: FamilySimulation(config=SimulationConfig.from_dict(cfg)).run(); print("engine ran")
except Exception as e: print("engine stops:", type(e).__name__, e)
P
