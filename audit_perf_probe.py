"""Throwaway perf-anti-pattern probe (Iteration 0 audit).

Conservative AST detectors. Goal: MEASURE how many high-confidence perf
findings real AI-generated code actually contains, before we build a product
pass. Not shipped; lives outside the package.

Usage: python audit_perf_probe.py <dir> [<dir> ...]
"""
import ast
import os
import sys
import glob
import json
from collections import Counter, defaultdict

STYLE_CTORS = {
    "Font", "Format", "NamedStyle", "PatternFill", "Alignment", "Border",
    "Side", "Color", "GradientFill", "Fill", "ParagraphStyle", "TableStyle",
}
RE_RECOMPILE_FUNCS = {"match", "search", "sub", "findall", "fullmatch", "split", "finditer"}
EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "site-packages",
                 ".tox", ".mypy_cache", ".pytest_cache", "node_modules", ".eggs"}


def _str_ish(node):
    """True if expression clearly involves a str (literal or f-string)."""
    for n in ast.walk(node):
        if isinstance(n, ast.JoinedStr):
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "str":
            return True
    return False


class Probe(ast.NodeVisitor):
    def __init__(self):
        self.findings = []            # (rule, lineno)
        self.loop_stack = []          # list of sets: names assigned within each active loop
        self.modules = set()          # module names bound by `import x` / `import x as y`
        self.list_consts = set()      # module-level names bound to list/tuple literals

    # ---- pre-pass: module-level imports and list constants ----
    def prescan(self, tree):
        for node in tree.body:
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.modules.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, ast.Assign) and isinstance(node.value, (ast.List, ast.Tuple)):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        self.list_consts.add(t.id)

    def _in_loop(self):
        return bool(self.loop_stack)

    def _invariant(self, name):
        return all(name not in assigned for assigned in self.loop_stack)

    def _enter(self, node):
        assigned = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                assigned.add(n.id)
        if isinstance(node, ast.For):
            for t in ast.walk(node.target):
                if isinstance(t, ast.Name):
                    assigned.add(t.id)
        self.loop_stack.append(assigned)

    def visit_For(self, node):
        self._enter(node)
        self.generic_visit(node)
        self.loop_stack.pop()

    def visit_While(self, node):
        self._enter(node)
        self.generic_visit(node)
        self.loop_stack.pop()

    def visit_AugAssign(self, node):
        if (self._in_loop() and isinstance(node.op, ast.Add)
                and isinstance(node.target, ast.Name) and _str_ish(node.value)):
            self.findings.append(("str-concat-in-loop", node.lineno))
        self.generic_visit(node)

    def visit_Compare(self, node):
        loop = "-in-loop" if self._in_loop() else ""
        for op, comp in zip(node.ops, node.comparators):
            if isinstance(op, (ast.In, ast.NotIn)):
                if isinstance(comp, (ast.List, ast.Tuple)) and len(comp.elts) >= 3 \
                        and all(isinstance(e, ast.Constant) for e in comp.elts):
                    # constant tuples/sets are folded to a LOAD_CONST by CPython
                    # (negligible gain); only a rebuilt *list* literal wastes work.
                    kind = "list" if isinstance(comp, ast.List) else "tuple"
                    self.findings.append((f"membership-on-{kind}-literal{loop}", node.lineno))
                elif (self._in_loop() and isinstance(comp, ast.Name)
                      and comp.id in self.list_consts):
                    self.findings.append(("membership-on-list-const-in-loop", node.lineno))
        self.generic_visit(node)

    def visit_Call(self, node):
        f = node.func
        # regex recompiled in loop
        if self._in_loop() and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                and f.value.id == "re":
            if f.attr == "compile":
                self.findings.append(("re-compile-in-loop", node.lineno))
            elif f.attr in RE_RECOMPILE_FUNCS and node.args \
                    and isinstance(node.args[0], ast.Constant):
                self.findings.append(("re-literal-call-in-loop", node.lineno))
        # loop-invariant module attr call: imported-module.func() inside loop
        if self._in_loop() and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                and f.value.id in self.modules and self._invariant(f.value.id):
            self.findings.append(("module-attr-call-in-loop", node.lineno))
        # style/format object built inside a loop (Excel/PDF)
        if self._in_loop():
            if isinstance(f, ast.Name) and f.id in STYLE_CTORS:
                self.findings.append(("style-object-in-loop", node.lineno))
            elif isinstance(f, ast.Attribute) and f.attr in ("add_format", "add_style"):
                self.findings.append(("style-object-in-loop", node.lineno))
        # excel libs
        name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
        if name == "load_workbook":
            self.findings.append(("openpyxl-read", node.lineno))
        if name == "Workbook":
            has_cm = any(isinstance(a, ast.Dict) for a in node.args) or \
                     any(k.arg == "options" for k in node.keywords)
            if not has_cm:
                self.findings.append(("xlsxwriter-workbook-check", node.lineno))
        self.generic_visit(node)


def iter_py(roots):
    for root in roots:
        if os.path.isfile(root):
            yield root
            continue
        for p in glob.glob(os.path.join(root, "**", "*.py"), recursive=True):
            parts = set(p.replace("\\", "/").split("/"))
            if not (parts & EXCLUDED_DIRS):
                yield p


def main(roots):
    per_rule = Counter()
    per_file = {}
    is_test = defaultdict(lambda: {"files": 0, "rules": Counter()})
    n_files = n_loops = n_funcs = 0
    skipped = 0
    for path in iter_py(roots):
        try:
            src = open(path, encoding="utf-8").read()
            tree = ast.parse(src)
        except Exception as e:
            skipped += 1
            continue
        n_files += 1
        n_loops += sum(isinstance(n, (ast.For, ast.While)) for n in ast.walk(tree))
        n_funcs += sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree))
        probe = Probe()
        probe.prescan(tree)
        probe.visit(tree)
        kind = "test" if os.path.basename(path).startswith("test_") or "tests" in path.replace("\\", "/").split("/") else "src"
        per_file[path] = probe.findings
        for rule, _ in probe.findings:
            per_rule[rule] += 1
            is_test[kind]["rules"][rule] += 1
        is_test[kind]["files"] += 1

    total = sum(per_rule.values())
    print(f"=== PERF PROBE ===")
    print(f"Files parsed: {n_files} (skipped {skipped}), loops: {n_loops}, functions: {n_funcs}")
    print(f"Total findings: {total}  ->  {total / n_files:.2f} findings/file")
    print(f"\nBy rule:")
    for rule, c in per_rule.most_common():
        print(f"  {c:4d}  {rule}")
    print(f"\nBy file kind:")
    for kind, d in is_test.items():
        t = sum(d["rules"].values())
        print(f"  {kind}: {d['files']} files, {t} findings ({t / max(d['files'],1):.2f}/file)")
    # top files
    ranked = sorted(per_file.items(), key=lambda kv: -len(kv[1]))
    print(f"\nTop files by findings:")
    for path, fs in ranked[:12]:
        if fs:
            print(f"  {len(fs):3d}  {os.path.relpath(path)}")
    # dump detail for review
    detail = {os.path.relpath(p): [(r, ln) for r, ln in fs] for p, fs in per_file.items() if fs}
    with open("audit_perf_findings.json", "w", encoding="utf-8") as fh:
        json.dump(detail, fh, indent=1, ensure_ascii=False)
    print(f"\nDetail written to audit_perf_findings.json")


if __name__ == "__main__":
    main(sys.argv[1:] or ["."])
