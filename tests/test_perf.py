import json

import pytest

from compact_code import cli, perf


def rules(src):
    return [f["rule"] for f in perf.analyze_source(src)]


def test_openpyxl_style_in_loop_flagged():
    src = ("from openpyxl.styles import Font\n"
           "def g(ws):\n"
           " for r in range(10):\n"
           "  ws.cell(r,1).font = Font(bold=True)\n")
    assert "openpyxl-style-in-loop" in rules(src)


def test_style_at_module_level_not_flagged():
    src = ("from openpyxl.styles import Font\n"
           "BOLD = Font(bold=True)\n"
           "def g(ws):\n"
           " for r in range(10):\n"
           "  ws.cell(r,1).font = BOLD\n")
    assert rules(src) == []


def test_xlsxwriter_add_format_in_loop_flagged():
    src = ("def g(wb, ws):\n"
           " for r in range(10):\n"
           "  fmt = wb.add_format({'bold': True})\n"
           "  ws.write(r, 0, r, fmt)\n")
    out = perf.analyze_source(src)
    assert [f["rule"] for f in out] == ["xlsxwriter-add_format-in-loop"]
    assert out[0]["severity"] == "high"


def test_add_format_outside_loop_not_flagged():
    src = ("def g(wb, ws):\n"
           " fmt = wb.add_format({'bold': True})\n"
           " for r in range(10):\n"
           "  ws.write(r, 0, r, fmt)\n")
    assert rules(src) == []


def test_str_concat_in_loop_flagged():
    src = "def g(xs):\n s = ''\n for x in xs:\n  s += str(x)\n return s\n"
    assert "str-concat-in-loop" in rules(src)


def test_numeric_augassign_in_loop_not_flagged():
    src = "def g(xs):\n t = 0\n for x in xs:\n  t += x\n return t\n"
    assert rules(src) == []


def test_regex_compile_in_loop_flagged():
    src = "import re\ndef g(xs):\n for x in xs:\n  m = re.compile('a+').match(x)\n"
    assert "regex-compile-in-loop" in rules(src)


def test_load_workbook_flagged():
    src = "from openpyxl import load_workbook\nwb = load_workbook('x.xlsx')\n"
    assert rules(src) == ["openpyxl-read"]


def test_constant_tuple_membership_not_flagged():
    # CPython folds this; measured ~0 gain -> deliberately not a rule.
    src = "def g(x):\n return x in ('a','b','c','d')\n"
    assert rules(src) == []


def test_findings_carry_gain_and_message():
    src = "def g(wb):\n for r in range(3):\n  wb.add_format({'bold':1})\n"
    f = perf.analyze_source(src)[0]
    assert f["gain"] and f["message"] and f["line"] == 3


def test_cli_perf_reports_and_never_writes(tmp_path, monkeypatch, capsys):
    p = tmp_path / "gen.py"
    body = ("from openpyxl.styles import Font\n"
            "def g(ws):\n"
            " for r in range(10):\n"
            "  ws.cell(r,1).font = Font(bold=True)\n")
    p.write_text(body, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["perf"]) == 0
    out = capsys.readouterr().out
    assert "openpyxl-style-in-loop" in out and "Advisory only" in out
    assert p.read_text(encoding="utf-8") == body  # untouched


def test_cli_perf_json(tmp_path, monkeypatch, capsys):
    p = tmp_path / "gen.py"
    p.write_text("def g(wb):\n for r in range(3):\n  wb.add_format({'b':1})\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["perf", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data and data[0]["rule"] == "xlsxwriter-add_format-in-loop"


def test_cli_perf_clean_project(tmp_path, monkeypatch, capsys):
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["perf"]) == 0
    assert "No perf suggestions" in capsys.readouterr().out
