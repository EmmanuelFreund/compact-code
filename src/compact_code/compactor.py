"""Deterministic AST-based Python compactor.

Removes comments, docstrings and type annotations (except functional
class-field annotations), strips blank lines, and re-indents to 1 space.
The program's AST is preserved: same logic, fewer tokens.
"""

import ast
import io
import tokenize


class _Transformer(ast.NodeTransformer):
    def __init__(self, keep_docstrings=False):
        self.keep_docstrings = keep_docstrings

    def _strip_doc(self, node):
        body = node.body
        if (
            not self.keep_docstrings
            and not getattr(node, "_keep_doc", False)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:] or [ast.Pass()]
        node.body = [self.visit(stmt) for stmt in body]
        return node

    def visit_Module(self, node):
        return self._strip_doc(node)

    def visit_ClassDef(self, node):
        return self._strip_doc(node)

    def visit_FunctionDef(self, node):
        return self._function(node)

    def visit_AsyncFunctionDef(self, node):
        return self._function(node)

    def _function(self, node):
        for arg in node.args.args + node.args.posonlyargs + node.args.kwonlyargs:
            arg.annotation = None
        if node.args.vararg:
            node.args.vararg.annotation = None
        if node.args.kwarg:
            node.args.kwarg.annotation = None
        node.returns = None
        return self._strip_doc(node)

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        # Bare class-field annotations are functional (dataclasses, NamedTuple,
        # TypedDict, pydantic): keep them.
        if node.value is None:
            return node
        if getattr(node, "_in_class", False):
            return node
        return ast.Assign(targets=[node.target], value=node.value)


def _mark_class_fields(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign):
                    stmt._in_class = True


def _protected_lines(source):
    """Line numbers interior to multi-line string tokens: their content must
    not be re-indented or blank-stripped."""
    protected = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
            protected.update(range(tok.start[0] + 1, tok.end[0] + 1))
    return protected


def compact_source(source, keep_docstrings=False, keep_module_docstring=False):
    """Return the compacted version of *source*.

    Raises SyntaxError if *source* is not valid Python.
    """
    tree = ast.parse(source)
    _mark_class_fields(tree)
    if keep_module_docstring:
        tree._keep_doc = True
    tree = _Transformer(keep_docstrings).visit(tree)
    ast.fix_missing_locations(tree)
    out = ast.unparse(tree)
    protected = _protected_lines(out)
    lines = []
    for lineno, line in enumerate(out.split("\n"), 1):
        if lineno in protected:
            lines.append(line)
            continue
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        lines.append(" " * (indent // 4) + line.lstrip())
    return "\n".join(lines) + "\n"


def _normalized_dump(source):
    """AST dump with docstrings/annotations stripped — the equivalence
    invariant shared by original and compacted code."""
    tree = ast.parse(source)
    _mark_class_fields(tree)
    tree = _Transformer(keep_docstrings=False).visit(tree)
    return ast.dump(tree)


def verify_equivalence(original, compacted):
    """True if *compacted* preserves the (normalized) AST of *original*."""
    return _normalized_dump(original) == _normalized_dump(compacted)
