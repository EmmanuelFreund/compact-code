# compact-code

**Dense Python for AI agents. Same behavior, fewer tokens.**

AI coding agents (Claude Code, Cursor, Codex...) read your code far more often than they write it. Every `Read`, every context refill re-pays the token weight of your code. But your code carries a lot the agent doesn't need to understand the logic: comments, docstrings, type annotations, blank lines, 4-space indentation.

`compact-code` strips those, **provably without changing the program** (the AST is preserved — your tests are the proof). It's a one-way minifier for the AI's eyes.

```
pip install compact-code
cd your-project
compact-code compact        # 3 seconds, AST-safe
pytest                      # your tests are the safety net
compact-code stats          # see what you now save on every read
```

> **Honest about what it costs.** Compaction is **lossy for prose**: comments and docstrings are *deleted*, not hidden — `expand` gives you a readable re-indented view, but it does **not** bring your comments back. Keep your original in git (this is git-reversible), or use `--keep-docstrings` to preserve them. Behavior is never lost; human-facing prose is. Best fit: codebases where the agent is the main reader, or new code written compact from the start.

## What it does

- removes comments, docstrings and type annotations (keeps functional class-field annotations: dataclasses, NamedTuple, pydantic)
- strips blank lines, re-indents to 1 space
- never touches string contents, public names, parameters or logic
- verifies AST equivalence on every file before writing — if the check fails, the file is skipped

## Measured results

Benchmarked with twin-codebase experiments (identical prompts, blind agents, real test suites as judges — full methodology in the repo):

| Scenario | Session-token savings |
|---|---|
| Surgical one-file fix | ~0% (agent barely reads code) |
| Maintenance on a fully compacted codebase | **~-28%** |
| Codebase exploration / audit (replicated n=3) | **~-52%** |

Quality: across 16 paired sessions, agents on compacted code passed **exactly the same test suites and evals** as agents on normal code. Zero measured loss.

**Codebase density gain: ~-31%** on normal Python (n=31 files, stdlib + real-world), measured with **Claude's actual tokenizer** (`count_tokens`, `claude-opus-4-8`) — range ~-15% to ~-58% per file; less if docstrings must be kept.

> Honest tokenizer note: the live counter uses tiktoken `o200k_base` (fast, offline) as a proxy. Validated against Claude's real tokenizer, it tracks the reduction **%** at ~0.92× (e.g. it reports -33% where Claude sees -31%) and **under-counts absolute tokens by ~1.5×** — so the dollar figures are conservative, not inflated. Run `compact-code compact --check --exact` for billing-grade numbers from Claude's tokenizer. Full data: [`VALIDATION_TOKENIZER.md`](VALIDATION_TOKENIZER.md).

## Commands

| Command | What it does |
|---|---|
| `compact-code compact [paths]` | compact `**/*.py` in place (skips `.venv`, `.git`, etc.) |
| `compact-code compact --check` | dry run: report savings without writing |
| `compact-code compact --exact` | count with Claude's real tokenizer (`count_tokens`) — billing-accurate, needs `anthropic` + `ANTHROPIC_API_KEY` |
| `compact-code compact --keep-docstrings` | keep docstrings (use when they are functional: CLI help text, doctests, flit) |
| `compact-code expand <file>` | print a readable 4-space-indented view (`--write` to rewrite in place) |
| `compact-code perf [paths]` | **advisory** perf suggestions (never rewrites): Excel/openpyxl/xlsxwriter anti-patterns, string-concat-in-loop, regex-compile-in-loop (`--json` for machine output) |
| `compact-code stats` | tokens and $ saved: per full read + cumulative real agent reads |
| `compact-code install-hook` | install a Claude Code hook that **auto-compacts every file the agent writes** and counts **real** savings on every read (`--project` for project-level) |

Install `compact-code[exact]` for tiktoken counts, or `compact-code[exact-claude]` to count with Claude's real tokenizer (`--exact`).

## Automatic compaction + live savings counter

```
compact-code install-hook    # one-time, hooks into Claude Code
# ... let your agent work ...
compact-code stats
# Agent savings so far: 142 reads of compacted files, 87,310 tokens saved (~$0.26).
```

Once installed, the hook does two things, with no further action from you:

- **On write** (`Write`/`Edit`/`MultiEdit`): the file the agent just wrote is compacted in place, AST-equivalence-checked first. New code stays dense automatically — you no longer have to re-run `compact`. This only happens inside a project that already opted in (a `.compact-code.json` manifest exists above the file); files in `.venv`, `.git`, etc. are skipped, and any file that fails the equivalence check is left untouched.
- **On read**: if the file is in this project's compaction manifest, the per-file saving (prorated for partial reads) is credited to a local ledger.

No network, no telemetry — everything stays in `.compact-code.json`. (Upgrading from an older read-only hook? Re-run `install-hook` once to migrate the matcher.)

## Perf suggestions (advisory, never auto)

`compact-code perf` is a separate, *advisory* pass — it prints suggestions and never touches your code. It only flags patterns whose gain is measured and real, and it tells you the honest size threshold:

```
compact-code perf scripts/
#   42  [high]   xlsxwriter-add_format-in-loop - ~4x faster, robust at all sizes
#   58  [medium] openpyxl-style-in-loop - size-dependent: ~0 under ~25k cells, up to ~2.8x on large sheets
```

Design rule: density is auto and provably behaviour-preserving; **perf is advisory only**, because most perf transforms change behaviour. Two things it deliberately does *not* do: flag constant-tuple membership (CPython already folds it — zero gain), and blanket-suggest memoization (memoizing a profiled hotspot can be *slower* when inputs rarely repeat — that needs runtime redundancy data, not static analysis).

### Runtime mode: `perf --profile`

Static analysis can't see where time actually goes, nor whether a hot function's inputs repeat. The runtime mode runs your command under a profiler and ranks the **hot functions in your project**, scoring each by **heat × argument-redundancy**:

```
compact-code perf --profile "-m pytest -q"      # or "build.py", or any "<args after python>"
#   29.8s   5,787 calls  scenarios.py:545 deal_matches()
#           [don't-memoize] hot but inputs rarely repeat (0% redundant) -> a cache would
#           not help (may even slow it). Reduce the call count or a better algorithm.
```

It only says "memoize?" when arguments genuinely repeat **and** reminds you the function must be deterministic & side-effect-free (a random/IO/generator with repeated args is not a cache candidate). This is the lesson made mechanical: memoizing a hot-but-unique function is a classic false win, and only runtime data tells the two apart.

## The honest fine print

- The gain is proportional to how much code your agent actually **reads**. Exploration-heavy and read-heavy sessions save the most; one-file quick fixes save nothing.
- Some docstrings are functional (click help text, doctests, flit metadata). Always run your test suite after compacting; on failure, restore via git and re-run with `--keep-docstrings`.
- The live counter uses tiktoken `o200k_base` as a fast proxy; it tracks Claude's reduction % at ~0.92× and under-counts absolute tokens ~1.5× (validated — see above). Use `--exact` for Claude-tokenizer numbers.

## License

MIT
