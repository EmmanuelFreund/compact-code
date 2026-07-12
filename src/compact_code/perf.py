"""Advisory perf analysis (never rewrites code).

Static AST detectors for a few high-confidence, high-value perf anti-patterns,
calibrated on real measurements (see AUDIT_PERF.md). Every finding carries an
honest gain estimate — including "size-dependent" where the win only shows up
on large inputs. This is *advisory*: it prints suggestions, it never edits.

Deliberately NOT included: constant-tuple membership (CPython already folds it;
measured ~0 gain) and blanket "memoize hot functions" (memoizing Bridge's #1
hotspot measured 25-88% *slower* — memoization needs runtime redundancy data,
which static analysis cannot provide; that lives behind `perf --profile`).
"""

import ast

# openpyxl style objects constructed per-cell in a loop. Sharing one instance is
# semantically identical. Gain is size-dependent: ~0 under ~25k cells, up to
# ~2.8x at ~100k cells (measured).
OPENPYXL_STYLES = {
    "Font", "PatternFill", "Alignment", "Border", "Side", "NamedStyle",
    "GradientFill", "Fill", "Color", "Protection",
}

RULES = {
    "xlsxwriter-add_format-in-loop": (
        "high",
        "~4x faster, robust at all sizes",
        "Cache the format: build it once (or memoize by spec) and reuse it; "
        "add_format in a loop rebuilds an identical format every cell.",
    ),
    "openpyxl-style-in-loop": (
        "medium",
        "size-dependent: ~0 under ~25k cells, up to ~2.8x on large sheets",
        "Create the style object once and reuse the reference; constructing "
        "Font/Fill/Alignment per cell is wasted work (and tokens).",
    ),
    "str-concat-in-loop": (
        "medium",
        "O(n^2) -> O(n) on large loops",
        "Accumulate into a list and ''.join(...) after the loop instead of += "
        "on a string each iteration.",
    ),
    "regex-compile-in-loop": (
        "medium",
        "avoids recompiling the pattern every iteration",
        "Hoist re.compile(...) above the loop (or use a module-level constant).",
    ),
    "openpyxl-read": (
        "low",
        "up to ~10x faster reads via python-calamine",
        "For read-only access, pass read_only=True, or read with "
        "python-calamine / pandas(engine='calamine') for large files.",
    ),
}


def _str_ish(node):
    for n in ast.walk(node):
        if isinstance(n, ast.JoinedStr):
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "str":
            return True
    return False


class _Visitor(ast.NodeVisitor):
    def __init__(self, filename):
        self.filename = filename
        self.findings = []
        self.depth = 0

    def _add(self, rule, lineno):
        self.findings.append({"file": self.filename, "line": lineno, "rule": rule})

    def _loop(self, node):
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_For = _loop
    visit_While = _loop

    def visit_AugAssign(self, node):
        if (self.depth and isinstance(node.op, ast.Add)
                and isinstance(node.target, ast.Name) and _str_ish(node.value)):
            self._add("str-concat-in-loop", node.lineno)
        self.generic_visit(node)

    def visit_Call(self, node):
        f = node.func
        if self.depth:
            if isinstance(f, ast.Name) and f.id in OPENPYXL_STYLES:
                self._add("openpyxl-style-in-loop", node.lineno)
            elif isinstance(f, ast.Attribute) and f.attr == "add_format":
                self._add("xlsxwriter-add_format-in-loop", node.lineno)
            elif (isinstance(f, ast.Attribute) and f.attr == "compile"
                  and isinstance(f.value, ast.Name) and f.value.id == "re"):
                self._add("regex-compile-in-loop", node.lineno)
        name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
        if name == "load_workbook":
            self._add("openpyxl-read", node.lineno)
        self.generic_visit(node)


def analyze_source(source, filename="<source>"):
    """Return a list of finding dicts for one source string.

    Each finding: {file, line, rule, severity, gain, message}. Raises
    SyntaxError if the source is not valid Python.
    """
    tree = ast.parse(source)
    v = _Visitor(filename)
    v.visit(tree)
    out = []
    for fnd in v.findings:
        sev, gain, msg = RULES[fnd["rule"]]
        out.append({**fnd, "severity": sev, "gain": gain, "message": msg})
    out.sort(key=lambda d: d["line"])
    return out
