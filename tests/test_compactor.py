import ast
import textwrap

import pytest

from compact_code import compact_source, expand_source, verify_equivalence

def test_expand_keeps_decorator_attached_to_class():
    src = "@dataclass\nclass A:\n x: int\n"
    out = expand_source(src)
    assert "@dataclass\n\n" not in out      # no blank line right after the decorator
    assert "@dataclass\nclass A:" in out


def test_expand_keeps_decorator_attached_to_method():
    src = "class A:\n @property\n def x(self):\n  return 1\n"
    out = expand_source(src)
    assert "    @property\n\n" not in out
    assert "    @property\n    def x(self):" in out


SAMPLE = textwrap.dedent('''
    """Module docstring."""
    import math
    from dataclasses import dataclass


    @dataclass
    class Point:
        """A point."""

        x: float
        y: float = 0.0

        def norm(self) -> float:
            """Euclidean norm."""
            # use hypot for stability
            return math.hypot(self.x, self.y)


    def scale(p: Point, k: float = 2.0) -> Point:
        result: Point = Point(p.x * k, p.y * k)
        return result
''')


def test_compact_preserves_ast_equivalence():
    out = compact_source(SAMPLE)
    assert verify_equivalence(SAMPLE, out)


def test_compact_removes_docstrings_comments_annotations():
    out = compact_source(SAMPLE)
    assert "docstring" not in out.lower()
    assert "#" not in out
    assert "-> float" not in out
    assert "k: float" not in out


def test_compact_keeps_class_field_annotations():
    out = compact_source(SAMPLE)
    assert "x: float" in out
    assert "y: float = 0.0" in out


def test_compact_one_space_indent_no_blank_lines():
    out = compact_source(SAMPLE)
    lines = out.rstrip("\n").split("\n")
    assert all(l.strip() for l in lines)
    body = [l for l in lines if l.startswith(" ")]
    assert body and any(l.startswith(" def") or l.startswith(" x:") for l in body)


def test_compact_runs_same():
    src = "def f(n: int) -> int:\n    '''doc'''\n    total = 0\n\n    for i in range(n):\n        total += i\n    return total\n"
    out = compact_source(src)
    ns1, ns2 = {}, {}
    exec(src, ns1)
    exec(out, ns2)
    assert ns1["f"](10) == ns2["f"](10) == 45


def test_multiline_strings_untouched():
    src = 'TEMPLATE = """line1\n\n    indented line\nline3"""\nx = 1\n'
    out = compact_source(src)
    ns = {}
    exec(out, ns)
    assert ns["TEMPLATE"] == "line1\n\n    indented line\nline3"


def test_keep_docstrings():
    out = compact_source(SAMPLE, keep_docstrings=True)
    assert '"""Module docstring."""' in out
    assert "Euclidean norm" in out
    assert "#" not in out


def test_keep_module_docstring_only():
    out = compact_source(SAMPLE, keep_module_docstring=True)
    assert "Module docstring" in out
    assert "Euclidean norm" not in out


def test_empty_function_gets_pass():
    out = compact_source('def f():\n    """doc only"""\n')
    ns = {}
    exec(out, ns)
    ns["f"]()


def test_syntax_error_raises():
    with pytest.raises(SyntaxError):
        compact_source("def broken(:\n")


def test_expand_roundtrip_is_valid_python():
    compacted = compact_source(SAMPLE)
    expanded = expand_source(compacted)
    ast.parse(expanded)
    assert "    " in expanded
    assert verify_equivalence(SAMPLE, expanded)


def test_expand_protects_multiline_strings():
    compacted = compact_source('T = """a\n\n b"""\ndef f():\n    return T\n')
    expanded = expand_source(compacted)
    ns = {}
    exec(expanded, ns)
    assert ns["T"] == "a\n\n b"
