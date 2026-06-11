import io
import json

import pytest

from compact_code import cli, hooks, ledger

SRC = "def f(x: int) -> int:\n    \"\"\"Doubles.\"\"\"\n    # comment\n    return x * 2\n"


@pytest.fixture
def compacted(tmp_path, monkeypatch):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(SRC, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    cli.main(["compact"])
    return tmp_path


def _ledger(root):
    manifest = json.loads((root / cli.MANIFEST).read_text(encoding="utf-8"))
    return manifest.get("ledger")


def test_record_read_accumulates(compacted):
    target = compacted / "pkg" / "mod.py"
    saved1 = ledger.record_read(str(target))
    saved2 = ledger.record_read(str(target))
    assert saved1 == saved2 > 0
    led = _ledger(compacted)
    assert led["reads"] == 2
    assert led["tokens_saved"] == pytest.approx(saved1 * 2)


def test_record_read_unknown_file(compacted):
    other = compacted / "pkg" / "other.py"
    other.write_text("x = 1\n", encoding="utf-8")
    assert ledger.record_read(str(other)) == 0
    assert _ledger(compacted) is None


def test_record_read_no_manifest(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("x = 1\n", encoding="utf-8")
    assert ledger.record_read(str(f)) == 0


def test_record_read_partial_prorated(compacted):
    target = compacted / "pkg" / "mod.py"
    full = ledger.record_read(str(target))
    total_lines = len(target.read_text(encoding="utf-8").splitlines())
    partial = ledger.record_read(str(target), limit=1)
    assert 0 < partial < full
    assert partial == pytest.approx(full / total_lines)


def test_hook_command_credits_read(compacted, monkeypatch):
    target = compacted / "pkg" / "mod.py"
    payload = {"tool_name": "Read", "tool_input": {"file_path": str(target)}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert cli.main(["hook"]) == 0
    assert _ledger(compacted)["reads"] == 1


def test_hook_command_survives_garbage(compacted, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert cli.main(["hook"]) == 0


def test_stats_shows_cumulative(compacted, capsys):
    ledger.record_read(str(compacted / "pkg" / "mod.py"))
    capsys.readouterr()
    cli.main(["stats"])
    out = capsys.readouterr().out
    assert "Agent savings so far: 1" in out


def test_install_hook_project(compacted, capsys):
    assert cli.main(["install-hook", "--project"]) == 0
    settings = json.loads(
        (compacted / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmds = [h["command"]
            for m in settings["hooks"]["PostToolUse"] for h in m["hooks"]]
    assert any("compact-code" in c and c.endswith(" hook") for c in cmds)


def test_install_hook_idempotent_and_merging(compacted):
    claude = compacted / ".claude"
    claude.mkdir()
    existing = {"permissions": {"allow": ["Bash(git *)"]},
                "hooks": {"PostToolUse": [
                    {"matcher": "Write", "hooks": [{"type": "command", "command": "echo hi"}]}]}}
    (claude / "settings.json").write_text(json.dumps(existing), encoding="utf-8")
    cli.main(["install-hook", "--project"])
    cli.main(["install-hook", "--project"])
    settings = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
    assert settings["permissions"]["allow"] == ["Bash(git *)"]
    post = settings["hooks"]["PostToolUse"]
    assert len(post) == 2
    cmds = [h["command"] for m in post for h in m["hooks"]]
    ours = [c for c in cmds if "compact-code" in c and c.endswith(" hook")]
    assert len(ours) == 1 and "echo hi" in cmds
