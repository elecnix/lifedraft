#!/bin/bash
# From the root of this checkout, venv's python first on PATH: bash scratch/quick.sh "$TMPDIR/595q"
# The reviewer's R1, R3 and R4, then every test of the file. About two minutes.
set -u
R=$PWD; O=$1; case $O in /*) ;; *) echo "give an absolute folder"; exit 2;; esac
mkdir -p "$O/home"; export HOME=$O/home PYTHONDONTWRITEBYTECODE=1
sed '/^# R2:/,$d' scratch/review2.py > "$O/review2.py"
PYTHONPATH=$R python "$O/review2.py" "$R" "$O/review"
PYTHONPATH=$R python -m pytest -q -p no:cacheprovider -n 2 tests/test_issue_595_no_home.py 2>&1 | tail -60
