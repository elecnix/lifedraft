#!/bin/bash
# Usage, from the root of this checkout, with the venv's python first on PATH:
#   bash scratch/run.sh "$TMPDIR/595"
# Everything is written under that folder.
set -u
R=$PWD; O=$1; case $O in /*) ;; *) echo "give an absolute folder"; exit 2;; esac
mkdir -p "$O/home" "$O/base" "$O/mut"; export HOME=$O/home PYTHONDONTWRITEBYTECODE=1 O
T="tests/test_issue_595_no_home.py"
echo "== 1. tests on the branch"
PYTHONPATH=$R python -m pytest -q -p no:cacheprovider -n 2 $T tests/test_issue_483_report_missing_field.py tests/test_issue_789_category_bests_label.py tests/test_output_plugins.py tests/test_simulate.py tests/test_compare_scenarios_ranking.py
echo "== 2. mutations: each must make $T fail"
git archive HEAD | tar -x -C "$O/base"; python scratch/mutate.py "$O/base" "$O/mut"
one() { cd "$O/mut/$1" && PYTHONPATH=$PWD python -m pytest -q -p no:cacheprovider tests/test_issue_595_no_home.py > "$O/$1.txt" 2>&1; r=$?; echo "$1 $([ $r -eq 1 ] && echo caught || echo "SURVIVED OR BROKEN, exit $r") $(tail -1 "$O/$1.txt")"; grep -m2 "^FAILED" "$O/$1.txt" | cut -c1-200; }
export -f one
ls "$O/mut" | xargs -P2 -I{} bash -c 'one {}'
