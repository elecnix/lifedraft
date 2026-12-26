"""Issue #649: only ``dollars.py`` and ``tax_data.py`` apply inflation to an amount.

An OAS amount given by the household was already multiplied by inflation inside a rule.
Growing it at the start of the year as well would have counted inflation twice, and the
result would have looked plausible. This guard reads the syntax tree of every engine
file and refuses arithmetic on an inflation rate anywhere else.

It doesn't see a growth taken as the ratio of two years of a published table. The minimum
tax grows its exemption that way (``countries/canada/amt.py``), which is issue #806.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = {"dollars.py", "tax_data.py"}
SKIPPED = {"tests", "tools", "examples"}
RATES = {"inflation", "indexation_rate", "price_growth"}
ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)


def _name(node):
    """The name a value is read under: a variable, a field, a key or a function."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return str(node.slice.value)
    if isinstance(node, ast.Call):
        return _name(node.func)
    return ""


def _is_rate(node, aliases):
    name = _name(node)
    return name in aliases or any(rate in name for rate in RATES)


def _inflation_arithmetic(source):
    """The lines that compute with an inflation rate, directly or through a variable."""
    tree = ast.parse(source)
    aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _is_rate(node.value, ()):
            aliases.update(t.id for t in node.targets if isinstance(t, ast.Name))
    lines = set()
    for node in ast.walk(tree):
        operands = []
        if isinstance(node, ast.BinOp) and isinstance(node.op, ARITHMETIC):
            operands = [node.left, node.right]
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ARITHMETIC):
            operands = [node.target, node.value]
        if any(_is_rate(operand, aliases) for operand in operands):
            lines.add(node.lineno)
    return sorted(lines)


def test_no_engine_file_computes_with_inflation():
    found = {}
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if (SKIPPED & set(relative.parts) or str(relative) in ALLOWED
                or any(part.startswith(".") for part in relative.parts)):
            continue
        lines = _inflation_arithmetic(path.read_text())
        if lines:
            found[str(relative)] = lines
    assert not found, (
        f"inflation is applied outside dollars.py: {found}. Use dollars.in_dollars_of, "
        f"or read an amount that the start of the year already converted.")


def test_the_guard_catches_planted_cases():
    assert _inflation_arithmetic(
        "def f(ctx, a, n):\n"
        "    factor = (1 + ctx.tax_indexation_rate) ** n\n"
        "    return a * factor\n") == [2]
    assert _inflation_arithmetic("rate = config.inflation\nx = y * (1 + rate)\n") == [2]
    assert _inflation_arithmetic("x = r - cfg['assumptions']['inflation']\n") == [1]
    # A word in a text or a plain read is not arithmetic.
    assert _inflation_arithmetic("x = 'inflation + 1'\ny = config.inflation\n") == []
