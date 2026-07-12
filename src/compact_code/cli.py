"""compact-code CLI: compact / expand / stats."""

import argparse
import glob
import json
import os
import sys

from . import compactor, expand, hooks, ledger, perf, tokens

MANIFEST = ".compact-code.json"
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "site-packages",
    ".tox", ".mypy_cache", ".pytest_cache", "node_modules", ".eggs",
}
DEFAULT_PRICE_PER_MTOK = 3.0  # USD, input tokens


def _iter_files(patterns):
    if not patterns:
        patterns = ["**/*.py"]
    seen = set()
    for pattern in patterns:
        if os.path.isdir(pattern):
            pattern = os.path.join(pattern, "**", "*.py")
        for path in glob.glob(pattern, recursive=True):
            path = os.path.normpath(path)
            parts = set(path.replace("\\", "/").split("/"))
            if parts & EXCLUDED_DIRS or path in seen or not path.endswith(".py"):
                continue
            seen.add(path)
            yield path


def _load_manifest():
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    return {"files": {}}


def _save_manifest(manifest):
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1)


def cmd_compact(args):
    count = tokens.count
    if getattr(args, "exact", False):
        try:
            tokens.count_claude("warmup")  # fail fast if SDK/key missing
        except RuntimeError as e:
            print(f"--exact unavailable: {e}")
            return 1
        count = tokens.count_claude
    manifest = _load_manifest()
    changed = skipped = before_total = after_total = 0
    for path in _iter_files(args.paths):
        source = open(path, encoding="utf-8").read()
        keep_module_doc = os.path.basename(path) == "__init__.py"
        try:
            out = compactor.compact_source(
                source,
                keep_docstrings=args.keep_docstrings,
                keep_module_docstring=keep_module_doc,
            )
        except SyntaxError as e:
            print(f"SKIP {path}: {e}")
            skipped += 1
            continue
        if not compactor.verify_equivalence(source, out):
            print(f"SKIP {path}: equivalence check failed (please report this bug)")
            skipped += 1
            continue
        before, after = count(source), count(out)
        before_total += before
        after_total += after
        if out != source:
            if not args.check:
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(out)
                manifest["files"][path.replace("\\", "/")] = {
                    "before": before, "after": after,
                }
            changed += 1
    if not args.check and changed:
        _save_manifest(manifest)
    saved = before_total - after_total
    pct = saved / before_total * 100 if before_total else 0
    verb = "would be compacted" if args.check else "compacted"
    if getattr(args, "exact", False):
        approx = " (exact, Claude tokenizer)"
    elif tokens.is_exact():
        approx = " (tiktoken o200k proxy; --exact for Claude's tokenizer)"
    else:
        approx = " (approx., install tiktoken or use --exact)"
    print(f"{changed} files {verb}, {skipped} skipped")
    print(f"{before_total:,} -> {after_total:,} tokens ({pct:.1f}% smaller){approx}")
    if not args.check and changed:
        print("Now run your test suite. If anything fails, restore (git) and retry "
              "with --keep-docstrings (some docstrings are functional: CLI help, doctests).")
    return 0


def cmd_expand(args):
    source = open(args.file, encoding="utf-8").read()
    out = expand.expand_source(source)
    if args.write:
        with open(args.file, "w", encoding="utf-8", newline="\n") as f:
            f.write(out)
        print(f"{args.file} expanded in place")
    else:
        sys.stdout.write(out)
    return 0


def cmd_stats(args):
    manifest = _load_manifest()
    files = manifest["files"]
    if not files:
        print("No compaction recorded here yet. Run `compact-code compact` first.")
        return 1
    before = sum(f["before"] for f in files.values())
    after = sum(f["after"] for f in files.values())
    saved = before - after
    pct = saved / before * 100 if before else 0
    dollars = saved / 1_000_000 * args.price
    print(f"Codebase: {before:,} -> {after:,} tokens ({pct:.1f}% smaller, {len(files)} files)")
    print(f"Every full read of this codebase by your agent now saves "
          f"{saved:,} tokens (~${dollars:.2f} at ${args.price}/Mtok input).")
    led = manifest.get("ledger")
    if led and led.get("reads"):
        led_saved = int(led["tokens_saved"])
        led_dollars = led_saved / 1_000_000 * args.price
        print(f"Agent savings so far: {led['reads']:,} reads of compacted files, "
              f"{led_saved:,} tokens saved (~${led_dollars:.2f}).")
    else:
        print("No agent reads recorded yet. Run `compact-code install-hook` to start "
              "counting real savings (Claude Code).")
    print("Sessions that read a lot of code (exploration, onboarding, refactors) "
          "benefit the most; surgical one-file fixes benefit little.")
    return 0


WRITE_TOOLS = {"Write", "Edit", "MultiEdit"}


def _compact_on_write(path):
    """Compact a file the agent just wrote, in place — but only inside a project
    that opted into compact-code (a parent manifest exists), and only if the
    result is AST-equivalent. Never raises: a hook must not break the agent."""
    abspath = os.path.abspath(path)
    parts = set(abspath.replace("\\", "/").split("/"))
    if parts & EXCLUDED_DIRS:
        return
    if ledger.find_manifest(os.path.dirname(abspath)) is None:
        return  # not a compact-code project: do nothing
    try:
        source = open(path, encoding="utf-8").read()
    except OSError:
        return
    keep_module_doc = os.path.basename(path) == "__init__.py"
    try:
        out = compactor.compact_source(source, keep_module_docstring=keep_module_doc)
    except SyntaxError:
        return
    if out == source or not compactor.verify_equivalence(source, out):
        return
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    ledger.record_compaction(path, tokens.count(source), tokens.count(out))


_SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def cmd_perf(args):
    if args.profile:
        return _cmd_perf_profile(args)
    findings = []
    skipped = 0
    for path in _iter_files(args.paths):
        try:
            src = open(path, encoding="utf-8").read()
            findings.extend(perf.analyze_source(src, path.replace("\\", "/")))
        except (OSError, SyntaxError):
            skipped += 1
    if args.json:
        print(json.dumps(findings, indent=1))
        return 0
    if not findings:
        print("No perf suggestions found. (Advisory only - nothing was changed.)")
        return 0
    by_file = {}
    for f in findings:
        by_file.setdefault(f["file"], []).append(f)
    for file in sorted(by_file):
        print(f"\n{file}")
        for f in sorted(by_file[file], key=lambda d: (_SEV_ORDER[d["severity"]], d["line"])):
            print(f"  {f['line']:>5}  [{f['severity']}] {f['rule']} - {f['gain']}")
            print(f"         {f['message']}")
    counts = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    print(f"\n{len(findings)} suggestions across {len(by_file)} files "
          f"({skipped} skipped). Advisory only - no files were changed.")
    for rule, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {c:>4}  {rule}")
    return 0


def _cmd_perf_profile(args):
    from . import perf_profile
    coll = perf_profile.profile_command(args.profile)
    findings = perf_profile.advise(coll, top=args.top)
    if args.json:
        print(json.dumps(findings, indent=1))
        return 0
    if not findings:
        print("No project functions were profiled (did the command run your code?).")
        return 0
    print(f"\nHot functions in your project (under {os.getcwd()}):\n")
    for f in findings:
        print(f"  {f['cum_s']:>7.2f}s  {f['calls']:>9,} calls  {f['file']}:{f['line']} {f['func']}()")
        print(f"            [{f['verdict']}] {f['advice']}")
    print("\nProfiling is approximate and advisory; nothing was changed.")
    return 0


def cmd_hook(args):
    try:
        payload = json.load(sys.stdin)
        tool_name = payload.get("tool_name", "")
        tool_input = payload.get("tool_input", {})
        path = tool_input.get("file_path")
        if path and path.endswith(".py"):
            if tool_name in WRITE_TOOLS:
                _compact_on_write(path)      # act: compact what was just written
            else:
                ledger.record_read(path, limit=tool_input.get("limit"))  # measure
    except Exception:
        pass
    return 0


def cmd_install_hook(args):
    path, installed = hooks.install(project=args.project)
    if installed:
        print(f"Hook installed in {path}.")
        print("Claude Code will now auto-compact every .py the agent writes "
              "(AST-checked, opted-in projects only) and credit token savings on "
              "every read. Restart Claude Code (or open /hooks) to activate.")
    else:
        print(f"Hook already installed in {path}.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="compact-code",
        description="Dense Python for AI agents. Same behavior, fewer tokens "
        "(AST-safe; lossy for comments/docstrings).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("compact", help="compact Python files in place (AST-safe)")
    p.add_argument("paths", nargs="*", help="files, dirs or globs (default: **/*.py)")
    p.add_argument("--keep-docstrings", action="store_true",
                   help="keep docstrings (use when they are functional: CLI help, doctests)")
    p.add_argument("--check", action="store_true", help="dry run, report savings only")
    p.add_argument("--exact", action="store_true",
                   help="count with Claude's real tokenizer (needs anthropic + "
                        "ANTHROPIC_API_KEY); slower but billing-accurate")
    p.set_defaults(func=cmd_compact)

    p = sub.add_parser("expand", help="print a readable view of a compacted file")
    p.add_argument("file")
    p.add_argument("--write", action="store_true", help="rewrite the file expanded")
    p.set_defaults(func=cmd_expand)

    p = sub.add_parser("perf", help="advisory perf suggestions (never rewrites code)")
    p.add_argument("paths", nargs="*", help="files, dirs or globs (default: **/*.py)")
    p.add_argument("--json", action="store_true", help="emit findings as JSON")
    p.add_argument("--profile", metavar="CMD",
                   help="runtime mode: profile a command (what you'd type after "
                        "`python`, e.g. \"-m pytest -q\" or \"build.py\") and rank "
                        "hot project functions, advising memoization only where "
                        "arguments actually repeat")
    p.add_argument("--top", type=int, default=12, help="hotspots to show (--profile)")
    p.set_defaults(func=cmd_perf)

    p = sub.add_parser("stats", help="show tokens (and $) saved in this project")
    p.add_argument("--price", type=float, default=DEFAULT_PRICE_PER_MTOK,
                   help="USD per million input tokens (default: 3.0)")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("hook", help="(internal) Claude Code PostToolUse hook, reads JSON on stdin")
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("install-hook",
                       help="install the Claude Code hook that counts real savings")
    p.add_argument("--project", action="store_true",
                   help="install in ./.claude/settings.json instead of ~/.claude/settings.json")
    p.set_defaults(func=cmd_install_hook)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
