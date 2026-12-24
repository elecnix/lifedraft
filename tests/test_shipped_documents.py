"""Issue #590: every document we ship runs under every command we document.

Documents are discovered from disk (``schema/example.json`` and every
``examples/**/input.json``), so a new example is covered without editing this
file. A command either succeeds or gives a refusal pinned in ``REFUSALS``; an
unpinned refusal fails, and so does a pinned one that stops happening.

The commands in the README's quick start are read from the README and run
exactly as written. Over the other documents, each command runs in a child
process, as a user runs it, and two are trimmed to keep this cheap:

* ``voi.py`` runs with ``--max-leaves 1 --no-cross-objective``. NOT covered:
  the other leaves' candidate values, and the cross-objective check.
* ``compare-scenarios`` (``simulate.py``) runs with ``--mc 2``, not the 500
  Monte Carlo paths it chooses by itself. It builds its real combination list and
  then evaluates only a covering subset of it (``covering_subset``): every
  value of every label dimension, and every RESP action with each of those
  values. NOT covered: all other combinations of dimensions.

``optimize.py`` is not run by this second group on an optimize-mode example:
``tests/test_examples_guard.py`` already runs it on that document and fails on
any refusal.

A pinned refusal stops the command while the document loads, so it says nothing
about what would happen to that document afterwards.
"""

import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_EXAMPLE = REPO_ROOT / "schema" / "example.json"
EXAMPLES_ROOT = REPO_ROOT / "examples"

COMMANDS = {
    "optimize": ["optimize.py"],
    "voi": ["voi.py", "--max-leaves", "1", "--no-cross-objective"],
    "next_action": ["next_action.py"],
    "provenance": ["provenance.py"],
    "compare-scenarios": [str(Path(__file__).resolve()), "--mc", "2"],
}

# The retired grandparents of the 4-generation schema example (#698, #72).
_RETIRED_ADULTS = (
    "Additional ADULTS ['gf', 'ggf', 'ggm', 'gm'] are retired, drawing a "
    "CPP/OAS/pension benefit"
)
REFUSALS = {
    ("schema/example.json", "optimize"): _RETIRED_ADULTS,
    ("schema/example.json", "voi"): _RETIRED_ADULTS,
    ("schema/example.json", "compare-scenarios"): _RETIRED_ADULTS,
}


def _relative(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def example_documents() -> list:
    return sorted(EXAMPLES_ROOT.rglob("input.json"))


def shipped_documents() -> list:
    return [SCHEMA_EXAMPLE, *example_documents()]


def _covered_by_examples_guard(document: Path) -> bool:
    meta = document.with_name("meta.json")
    return meta.is_file() and json.loads(meta.read_text())["mode"] == "optimize"


def quick_start_commands() -> list:
    """``(script, arguments)`` for every command in the README's quick start."""
    readme = (REPO_ROOT / "README.md").read_text()
    section = readme.split("## Quick start", 1)[1].split("\n## ", 1)[0]
    return [(script, shlex.split(rest, comments=True))
            for script, rest in re.findall(r"^python (\S+\.py)(.*)$", section, re.M)]


QUICK_START = quick_start_commands()
_RUN_BY_QUICK_START = {
    (args[args.index("--input") + 1], script.removesuffix(".py"))
    for script, args in QUICK_START if "--input" in args
}

CASES = [
    pytest.param(document, command, id=f"{_relative(document)}-{command}")
    for document in shipped_documents()
    for command in COMMANDS
    if (_relative(document), command) not in _RUN_BY_QUICK_START
    and not (command == "optimize" and _covered_by_examples_guard(document))
]


def _run(argv: list, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *argv], cwd=cwd, capture_output=True, text=True,
        timeout=900, env={**os.environ, "HOME": str(cwd)},
    )


def _refused(proc: subprocess.CompletedProcess) -> bool:
    # optimize.py and voi.py can refuse and still exit 0.
    return (proc.returncode != 0
            or re.search(r"^Error:|CANNOT COMPUTE", proc.stdout, re.M) is not None)


def covering_subset(combinations: list) -> list:
    """The combinations that first show a label part, or a RESP action beside
    a label part. A keep scenario has no RESP part in its label."""
    seen = set()
    subset = []
    for combo in combinations:
        parts = combo["overlay"].label.split(" | ")
        resp = next((p for p in parts if p.startswith("RESP ")), "RESP keep")
        keys = {(resp, part) for part in parts if part != resp} | {(resp,)}
        if keys - seen:
            seen |= keys
            subset.append(combo)
    return subset


def test_discovery_finds_the_shipped_documents():
    assert SCHEMA_EXAMPLE.is_file()
    assert example_documents(), f"no examples/**/input.json under {EXAMPLES_ROOT}"


def test_the_quick_start_documents_the_four_commands():
    assert sorted(script for script, _ in QUICK_START) == [
        "next_action.py", "optimize.py", "provenance.py", "voi.py"]


def test_every_quick_start_line_is_an_install_step_or_a_command_run_here():
    readme = (REPO_ROOT / "README.md").read_text()
    block = readme.split("## Quick start", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    lines = [line for line in block.splitlines()
             if line.strip() and not line.startswith(("#", "uv sync"))]
    assert len(lines) == len(QUICK_START), f"a command this file cannot read: {lines}"


@pytest.mark.parametrize(
    "script, args", QUICK_START, ids=[script for script, _ in QUICK_START])
def test_quick_start_command_runs_as_written(script, args, tmp_path):
    # The repository root's inputs, seen from a directory the test may write in.
    for name in ("examples", "schema"):
        (tmp_path / name).symlink_to(REPO_ROOT / name)
    proc = _run([str(REPO_ROOT / script), *args], tmp_path)
    assert not _refused(proc), f"refused:\n{(proc.stdout + proc.stderr)[-3000:]}"
    assert proc.stdout.strip(), "succeeded and printed nothing"
    if "--json" in args:
        report = tmp_path / args[args.index("--json") + 1]
        assert json.loads(report.read_text())["scenarios"]


def test_every_pinned_refusal_names_a_case_that_runs():
    cases = {(_relative(p.values[0]), p.values[1]) for p in CASES}
    assert set(REFUSALS) <= cases


@pytest.mark.parametrize("document, command", CASES)
def test_documented_command_on_shipped_document(document, command, tmp_path):
    script, *flags = COMMANDS[command]
    report = tmp_path / "report.json"
    if command == "optimize":
        flags = [*flags, "--json", str(report)]
    proc = _run(
        [str(REPO_ROOT / script), "--input", str(document), *flags], tmp_path)
    output = proc.stdout + proc.stderr
    refused = _refused(proc)
    reason = REFUSALS.get((_relative(document), command))
    if reason is None:
        assert not refused, f"unpinned refusal:\n{output[-3000:]}"
        assert proc.stdout.strip(), "succeeded and printed nothing"
        if command == "optimize":
            assert json.loads(report.read_text())["scenarios"]
    else:
        assert refused, "pinned refusal no longer happens: remove it from REFUSALS"
        assert reason in output, f"refused for another reason:\n{output[-3000:]}"
        # The same message can carry a second reason about other people.
        assert "are neither the selected couple" not in output


# ── A cash-out keeps the children's declared history ─────────────────

def _under_16_household(cesg_per_grant_year: int, until_age: int) -> dict:
    """The simulate-mode example with both children under 16 and a declared
    RESP history of eight grant years per child (fabricated round numbers)."""
    doc = json.loads(
        (EXAMPLES_ROOT / "lifedraft" / "single-run-two-adult" / "input.json")
        .read_text())
    doc["decisions"]["horizon"]["until_age"] = until_age
    births = {"ca": "2014-04-22", "cb": "2016-01-09"}
    for person in doc["people"]:
        if person["id"] in births:
            person["birth_date"] = births[person["id"]]
    account = next(a for a in doc["accounts"] if a["kind"] == "resp")
    for child in account["resp"]["beneficiary_history"]:
        for grant in child["grants"]:
            grant["cesg_received"] = cesg_per_grant_year
    account["resp"]["cesg_received"] = cesg_per_grant_year * sum(
        len(c["grants"]) for c in account["resp"]["beneficiary_history"])
    account["balance"]["amount"] = 60_000
    return doc


def _resp_balances_after_cash_out(doc: dict, tmp_path: Path) -> list:
    """Run the first RESP-collapse combination compare-scenarios builds, after
    checking that it hands the engine the history the document declares."""
    import input_contract
    import scenario_discovery
    import scenario_overlay
    import simulate

    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    base = input_contract.load_and_map(str(path))
    combinations = simulate.build_all_overlays(
        base, scenario_discovery.discover_anchors(base))
    combo = next(c for c in combinations
                 if "RESP collapse" in c["overlay"].label)
    emptied = scenario_overlay.build_overlay_config(base, combo["overlay"])
    assert (emptied["accounts"]["resp_composition"]["beneficiary_history"]
            == base["accounts"]["resp_composition"]["beneficiary_history"])
    result = simulate.evaluate_overlay(
        base, combo["overlay"], strategy_alloc=combo["strategy_alloc"])
    return [row["resp_balance"] for row in result["year_by_year"]]


def test_cash_out_counts_past_grants_against_the_lifetime_limit(tmp_path):
    """Repaid or paid-out CESG does not come back as grant room (ESDC RESP
    provider user guide, section 3.5.12.1). A child with $7,000 of the $7,200
    lifetime CESG already received can earn $200 more, so the emptied plan must
    grow less than the same plan for a child with $800 received. The horizon
    (p1 to age 49) ends before either child turns 16."""
    near_limit = _resp_balances_after_cash_out(
        _under_16_household(875, until_age=49), tmp_path)
    far_from_limit = _resp_balances_after_cash_out(
        _under_16_household(100, until_age=49), tmp_path)
    assert max(far_from_limit) > 0, "the scenario never contributes to the RESP"
    assert max(near_limit) < max(far_from_limit)


def test_cash_out_keeps_the_history_the_age_16_gate_needs(tmp_path):
    """The same household over the whole horizon: each child turns 16, when
    the CESG test reads the contributions made before age 15."""
    balances = _resp_balances_after_cash_out(
        _under_16_household(100, until_age=95), tmp_path)
    assert max(balances) > 0


if __name__ == "__main__":
    # The child process of the compare-scenarios cases: simulate.py's own
    # main(), with its combination list reduced to the covering subset.
    sys.path.insert(0, str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("simulate", REPO_ROOT / "simulate.py")
    simulate = importlib.util.module_from_spec(spec)
    sys.modules["simulate"] = simulate
    spec.loader.exec_module(simulate)
    build = simulate.build_all_overlays

    def build_subset(cfg, anchors):
        subset = covering_subset(build(cfg, anchors))
        if not subset:
            raise SystemExit("compare-scenarios built no combination to evaluate")
        return subset

    simulate.build_all_overlays = build_subset
    simulate.main()
