import json

import pytest

from compact_code import cli, perf_profile

# A script with two hot functions: redundant() gets repeated args (cacheable),
# unique() gets distinct args every call (caching would not help).
SCRIPT = """
def redundant(x):
    return x * x

def unique(x):
    return x * x

def main():
    for i in range(2000):
        redundant(i % 7)     # only 7 distinct inputs -> very redundant
        unique(i)            # all distinct
main()
"""


@pytest.fixture
def script(tmp_path, monkeypatch):
    p = tmp_path / "work.py"
    p.write_text(SCRIPT, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return p


def _by_name(findings):
    return {f["func"]: f for f in findings}


def test_profile_measures_redundancy(script):
    coll = perf_profile.profile_command("work.py")
    f = _by_name(perf_profile.advise(coll))
    assert "redundant" in f and "unique" in f
    assert f["redundant"]["unique_args"] == 7
    assert f["redundant"]["redundancy"] > 0.9
    assert f["redundant"]["verdict"] == "memoize?"
    assert f["unique"]["redundancy"] < 0.1
    assert f["unique"]["verdict"] == "don't-memoize"


def test_profile_counts_calls(script):
    coll = perf_profile.profile_command("work.py")
    f = _by_name(perf_profile.advise(coll))
    assert f["redundant"]["top_calls"] == 2000
    assert f["unique"]["top_calls"] == 2000


def test_cli_perf_profile_json(script, capsys):
    assert cli.main(["perf", "--profile", "work.py", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    verdicts = {d["func"]: d["verdict"] for d in data}
    assert verdicts.get("redundant") == "memoize?"
    assert verdicts.get("unique") == "don't-memoize"


def test_cli_perf_profile_human(script, capsys):
    assert cli.main(["perf", "--profile", "work.py"]) == 0
    out = capsys.readouterr().out
    assert "Hot functions" in out and "memoize?" in out


def test_profile_module_mode(tmp_path, monkeypatch):
    pkg = tmp_path / "mymod.py"
    pkg.write_text(SCRIPT, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    coll = perf_profile.profile_command("-m mymod")
    f = _by_name(perf_profile.advise(coll))
    assert f.get("redundant", {}).get("verdict") == "memoize?"


def test_profile_survives_sysexit(tmp_path, monkeypatch):
    p = tmp_path / "boom.py"
    p.write_text("def f(x):\n return x\nf(1)\nimport sys\nsys.exit(3)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    coll = perf_profile.profile_command("boom.py")  # must not raise
    assert isinstance(perf_profile.advise(coll), list)
