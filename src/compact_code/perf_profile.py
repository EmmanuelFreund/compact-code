"""Profiling-guided perf advisory (runtime, opt-in via `perf --profile`).

Static analysis cannot see where a program actually spends time, nor whether a
hot function's inputs repeat. This runs the target command under sys.setprofile,
which exposes each call's frame — so we can measure, per project function:

  * cumulative time + call count  (where the time goes)
  * argument redundancy           (1 - unique_args / top_level_calls)

The redundancy number is the whole point: memoizing a hot function only helps
when its inputs repeat. On Bridge, hcp is 44% of runtime but ~5% redundant
(random deals) -> memoizing it measured *slower*. This advisor reproduces that:
it recommends memoization only when redundancy is high, and otherwise flags the
hotspot for algorithmic work (reduce the call count) instead.

Limitations (honest): setprofile timing is approximate (good enough to rank);
argument keys use hash()/repr() so objects without value-based hashing may look
less redundant than they are — a *conservative* bias (we won't wrongly suggest a
cache). Recursive self-calls are not double-counted (redundancy is measured at
the outermost entry only).
"""

import os
import runpy
import shlex
import sys
import time


class _Collector:
    def __init__(self, project_root):
        self.root = os.path.abspath(project_root)
        self.calls = {}     # code -> call count
        self.cum = {}       # code -> cumulative seconds
        self.args = {}      # code -> {"n": top-level calls, "keys": set, "depth": int}
        self._stack = []    # (code, start_time)

    def _in_project(self, code):
        raw = code.co_filename
        if "<" in raw or not raw.endswith(".py"):
            return False  # <frozen ...>, <string>, builtins
        fn = os.path.abspath(raw)
        return fn.startswith(self.root) and "site-packages" not in fn \
            and os.sep + ".venv" + os.sep not in fn

    def _argkey(self, code, frame):
        names = code.co_varnames[: code.co_argcount]
        vals = tuple(frame.f_locals.get(n) for n in names)
        try:
            return hash(vals)
        except Exception:
            try:
                return hash(repr(vals))
            except Exception:
                return None

    def __call__(self, frame, event, arg):
        if event == "call":
            code = frame.f_code
            self._stack.append((code, time.perf_counter()))
            self.calls[code] = self.calls.get(code, 0) + 1
            if self._in_project(code):
                a = self.args.get(code)
                if a is None:
                    a = self.args[code] = {"n": 0, "keys": set(), "depth": 0}
                if a["depth"] == 0:
                    k = self._argkey(code, frame)
                    if k is not None:
                        a["n"] += 1
                        a["keys"].add(k)
                a["depth"] += 1
        elif event == "return" and self._stack:
            code, start = self._stack.pop()
            self.cum[code] = self.cum.get(code, 0.0) + (time.perf_counter() - start)
            a = self.args.get(code)
            if a and a["depth"] > 0:
                a["depth"] -= 1


def profile_command(command, project_root=None):
    """Run *command* (a string of args you'd pass after `python`) under a
    profiler. Returns a _Collector. Restores sys state afterwards."""
    project_root = project_root or os.getcwd()
    argv = shlex.split(command, posix=(os.name != "nt"))
    if not argv:
        raise ValueError("empty --profile command")
    coll = _Collector(project_root)
    old_argv, old_path = sys.argv[:], sys.path[:]
    if "" not in sys.path and os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    sys.setprofile(coll)
    try:
        if argv[0] == "-m":
            if len(argv) < 2:
                raise ValueError("--profile '-m' needs a module name")
            sys.argv = argv[1:]
            runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
        else:
            script = os.path.abspath(argv[0])
            sys.argv = [script] + argv[1:]
            runpy.run_path(script, run_name="__main__")
    except SystemExit:
        pass
    finally:
        sys.setprofile(None)
        sys.argv, sys.path = old_argv, old_path
    return coll


def advise(coll, top=12):
    """Turn collected stats into ranked hotspot findings with memo advice."""
    project = [c for c in coll.cum if coll._in_project(c)]
    project.sort(key=lambda c: coll.cum.get(c, 0.0), reverse=True)
    out = []
    for code in project[:top]:
        a = coll.args.get(code, {"n": 0, "keys": set()})
        n, uniq = a["n"], len(a["keys"])
        redundancy = (1 - uniq / n) if n else 0.0
        calls = coll.calls.get(code, 0)
        cum = coll.cum.get(code, 0.0)
        if n >= 50 and redundancy >= 0.5:
            verdict = "memoize?"
            advice = (f"{redundancy*100:.0f}% of calls repeat arguments -> a "
                      f"functools.lru_cache could pay off. ONLY if the function is "
                      f"deterministic & side-effect-free (same args always give the "
                      f"same result): a random/IO/generator function with repeated "
                      f"args is NOT a memoization candidate.")
        elif n >= 50 and redundancy < 0.2:
            verdict = "don't-memoize"
            advice = (f"hot but inputs rarely repeat ({redundancy*100:.0f}% redundant) "
                      f"-> a cache would not help (may even slow it). Reduce the call "
                      f"count or use a better algorithm instead.")
        else:
            verdict = "review"
            advice = (f"{redundancy*100:.0f}% redundant over {n} top-level calls - "
                      f"borderline; measure before caching.")
        out.append({
            "func": code.co_name,
            "file": os.path.relpath(code.co_filename),
            "line": code.co_firstlineno,
            "calls": calls,
            "cum_s": round(cum, 3),
            "top_calls": n,
            "unique_args": uniq,
            "redundancy": round(redundancy, 3),
            "verdict": verdict,
            "advice": advice,
        })
    return out
