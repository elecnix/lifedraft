#!/usr/bin/env python3
"""Issue #483 (DP#32) guard: the reporting layer may not read a number through
a silent default.

The defect this locks shut: ``output_plugins.py`` read **153** displayed values
as ``row.get(key, 0)``. An absent ``net_benefit`` printed as ``$0`` -- a
plausible figure, indistinguishable from a real one. For a financial rehearsal
tool that is worse than a crash, because a reader acts on it.

The rule this test enforces over the reporting modules:

    A numeric default in a ``.get(...)`` read is banned. Absence is either a
    loud failure (``Fields.num``/``.text``/...) or a DECLARED optional
    (``Fields.opt_num(..., reason=...)``), which states in words why absence
    really is a value.

Why an AST walk and not a regex: the same text appears inside the docstrings
that explain the fix (``Pre-#789 this read ``r.get('cash_out', 0)``...``), and
a text scan would flag the explanation as the violation. Parsing the module
also means a comment or docstring can never hide a live call site.
"""
from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The reporting layer this issue governs. ``report_fields.py`` is the one
#: module allowed to *implement* the loud accessors, and it must not smuggle a
#: numeric default into them.
GUARDED_MODULES = ('output_plugins.py', 'report_fields.py')


def _numeric_defaults(path: Path):
    """Yield ``(lineno, key, default)`` for every ``.get(<literal>, <number>)``."""
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == 'get'):
            continue
        if len(node.args) < 2:
            continue
        key, default = node.args[0], node.args[1]
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            continue
        # bool is an int in Python; a `True`/`False` default is not a zero.
        if isinstance(default, ast.Constant) and isinstance(default.value, (int, float)) \
                and not isinstance(default.value, bool):
            yield node.lineno, key.value, default.value


def test_no_numeric_get_default_in_the_reporting_layer():
    """A number the report DISPLAYS is never read through ``.get(key, 0)``.

    Fix a finding by reading through ``report_fields.Fields``: ``num``/``text``
    raise when the field is absent (the fix #483 asks for), and ``opt_num``
    takes a ``reason`` saying why this particular absence is a real value.
    """
    findings = []
    for name in GUARDED_MODULES:
        for lineno, key, default in _numeric_defaults(REPO_ROOT / name):
            findings.append(f"  {name}:{lineno}: .get({key!r}, {default!r})")
    assert not findings, (
        "DP#32/#483: the reporting layer reads displayed numbers through a "
        "silent default. A missing field must fail the report loudly (naming "
        "the field and the report) or be read through Fields.opt_num(..., "
        "reason=...) with the reason stated:\n" + "\n".join(sorted(findings))
    )


def test_the_guard_would_catch_the_original_defect(tmp_path):
    """The scan must actually fire on the shape #483 reported.

    A guard that cannot fail on ``r.get('net_benefit', 0)`` -- the exact line
    the issue opens with -- is decoration. This drives the REAL detector
    (``_numeric_defaults``) over a synthetic module, so a regression inside the
    detector fails here too; re-implementing the predicate in the test would
    pass even if the detector stopped matching (Cite's finding on the first
    version of this test).
    """
    script = tmp_path / 'synthetic_report.py'
    script.write_text(
        "def render(r):\n"
        "    return r.get('net_benefit', 0)\n"
    )
    assert list(_numeric_defaults(script)) == [(2, 'net_benefit', 0)], (
        "the numeric-.get detector no longer matches the defect #483 exists "
        "to prevent")


def test_the_detector_ignores_the_calls_that_are_not_a_silent_zero(tmp_path):
    """The complement: a one-argument ``.get``, a non-literal default, and a
    ``bool`` default are NOT the defect, and flagging them would push authors
    to an allowlist instead of a fix."""
    script = tmp_path / 'allowed_report.py'
    script.write_text(
        "def render(r, key):\n"
        "    a = r.get('x')\n"              # None sentinel, no default
        "    b = r.get('y', 'text')\n"       # not a number
        "    c = r.get('z', False)\n"        # bool is not zero
        "    d = r.get(key, 0)\n"            # non-literal key
        "    return a, b, c, d\n"
    )
    assert list(_numeric_defaults(script)) == []


def test_optional_reads_state_a_reason_in_the_reporting_layer():
    """Every ``opt_num``/``opt_text``/``opt_mapping`` call must pass ``reason=``.

    This is the other half of the guard: banning the silent zero is worthless
    if ``opt_num(key, absent=0.0)`` becomes a synonym for it. The reason is the
    price of declaring an absence legitimate, and it must be a real sentence
    (``report_fields._require_reason`` enforces the minimum length at runtime;
    this pins the keyword at every call site).
    """
    missing = []
    for name in GUARDED_MODULES:
        tree = ast.parse((REPO_ROOT / name).read_text(), filename=name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else None)
            if attr not in ('opt_num', 'opt_text', 'opt_mapping'):
                continue
            if not any(kw.arg == 'reason' for kw in node.keywords):
                missing.append(f"  {name}:{node.lineno}: {attr}(...) without reason=")
    assert not missing, (
        "issue #483: a declared optional must say WHY absence is a value:\n"
        + "\n".join(sorted(missing))
    )
