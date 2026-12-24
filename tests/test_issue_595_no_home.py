"""``compare-scenarios`` for a household that owns no home (issue #595).

The household is the small one of ``test_compare_scenarios_ranking`` without its
home and the debts secured on it. All figures are fabricated round numbers.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_compare_scenarios_ranking import _doc

_ROOT = Path(__file__).resolve().parent.parent


def _renter():
    doc = _doc(until_age=50)
    doc["properties"] = []
    doc["liabilities"] = [debt for debt in doc["liabilities"]
                          if debt["kind"] not in ("mortgage", "heloc")]
    doc["decisions"]["mortgage"]["refinance_options"] = [
        {"id": "stay", "label": "No refinance", "cash_out": 0, "amortization_years": 20},
        {"id": "borrow", "label": "Cash out $50k", "cash_out": 50_000,
         "amortization_years": 20},
    ]
    return doc


@pytest.fixture(scope="module")
def command(tmp_path_factory):
    """Run the command as a person does, once per set of flags."""
    runs = {}

    def run(*flags):
        if flags not in runs:
            out = tmp_path_factory.mktemp("no_home")
            source = out / "input.json"
            source.write_text(json.dumps(_renter()))
            runs[flags] = SimpleNamespace(out=out, process=subprocess.run(
                [sys.executable, str(_ROOT / "simulate.py"), "--input", str(source),
                 "--csv", str(out / "r.csv"), "--json", str(out / "r.json"), *flags],
                cwd=_ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL))
        return runs[flags]

    return run


def _ranked(run):
    assert run.process.returncode == 0, run.process.stderr
    with open(run.out / "r.csv", newline="") as f:
        return list(csv.DictReader(f))


def test_command_ranks_plans_without_a_home(command):
    assert len(_ranked(command())) > 1


def test_optimize_command_ranks_plans_without_a_home(command):
    assert len(_ranked(command("--optimize"))) > 1
