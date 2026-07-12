import json
import os
import subprocess
import sys

import pytest

from compact_code import cli

SRC = "def f(x: int) -> int:\n    \"\"\"Doubles.\"\"\"\n    # comment\n    return x * 2\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(SRC, encoding="utf-8")
    (tmp_path / "pkg" / "__init__.py").write_text('"""Pkg."""\n', encoding="utf-8")
    (tmp_path / ".venv" / "lib").mkdir(parents=True)
    (tmp_path / ".venv" / "lib" / "junk.py").write_text(SRC, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_compact_check_does_not_write(project):
    assert cli.main(["compact", "--check"]) == 0
    assert (project / "pkg" / "mod.py").read_text(encoding="utf-8") == SRC
    assert not (project / cli.MANIFEST).exists()


def test_compact_writes_and_records_manifest(project):
    assert cli.main(["compact"]) == 0
    out = (project / "pkg" / "mod.py").read_text(encoding="utf-8")
    assert "comment" not in out and "Doubles" not in out
    manifest = json.loads((project / cli.MANIFEST).read_text(encoding="utf-8"))
    assert any(p.endswith("mod.py") for p in manifest["files"])


def test_compact_skips_excluded_dirs(project):
    cli.main(["compact"])
    junk = (project / ".venv" / "lib" / "junk.py").read_text(encoding="utf-8")
    assert junk == SRC


def test_init_module_docstring_kept(project):
    cli.main(["compact"])
    init = (project / "pkg" / "__init__.py").read_text(encoding="utf-8")
    assert "Pkg." in init


def test_stats_after_compact(project, capsys):
    cli.main(["compact"])
    capsys.readouterr()
    assert cli.main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "saves" in out and "$" in out


def test_stats_without_manifest(project, capsys):
    assert cli.main(["stats"]) == 1


def test_expand_stdout(project, capsys):
    cli.main(["compact"])
    capsys.readouterr()
    assert cli.main(["expand", os.path.join("pkg", "mod.py")]) == 0
    out = capsys.readouterr().out
    assert "    return x * 2" in out


def test_compact_exact_uses_claude_counter(project, monkeypatch, capsys):
    from compact_code import tokens
    monkeypatch.setattr(tokens, "count_claude", lambda text, model=None: len(text))
    assert cli.main(["compact", "--check", "--exact"]) == 0
    out = capsys.readouterr().out
    assert "exact, Claude tokenizer" in out


def test_compact_exact_fails_cleanly_without_sdk(project, monkeypatch, capsys):
    from compact_code import tokens

    def boom(text, model=None):
        raise RuntimeError("anthropic not installed")
    monkeypatch.setattr(tokens, "count_claude", boom)
    assert cli.main(["compact", "--check", "--exact"]) == 1
    assert "--exact unavailable" in capsys.readouterr().out


def test_entry_point_runs():
    result = subprocess.run(
        [sys.executable, "-m", "compact_code.cli", "--help"],
        capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")},
    )
    assert result.returncode == 0
    assert "compact" in result.stdout
