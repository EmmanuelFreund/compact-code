"""Profiling-guided perf measurement (throwaway).

Hotspot from cProfile on Bridge: endplay.evaluate.hcp = ~44% cum runtime,
~294k top-level calls. Question: does memoizing hcp actually speed up the real
workload, and why/why not? We measure redundancy (call vs unique keys) AND
end-to-end wall time, baseline vs memoized.
"""
import os, sys, time, functools

BRIDGE = r"C:\Users\Manu\Mianu\Bridge"
sys.path.insert(0, BRIDGE)

import endplay.evaluate as ev
from endplay.types import Hand
_orig_hcp = ev.hcp

# --- instrumentation / memo state ---
stats = {"calls": 0, "hand_calls": 0}
_seen = set()
_cache = {}


def _key(obj):
    if isinstance(obj, Hand):
        return bytes(obj._data)
    return None


def instrumented(obj, *a, **k):
    stats["calls"] += 1
    key = _key(obj)
    if key is not None:
        stats["hand_calls"] += 1
        _seen.add(key)
    return _orig_hcp(obj, *a, **k)


def memoized(obj, *a, **k):
    key = _key(obj) if not a and not k else None
    if key is not None:
        v = _cache.get(key)
        if v is None:
            v = _orig_hcp(obj)
            _cache[key] = v
        return v
    return _orig_hcp(obj, *a, **k)


# import after we have _orig_hcp captured (so Bridge modules bind the original)
from bridge_poc.bidding_engine import generate_scenario_deal
from bridge_poc.scenarios import SCENARIOS_BY_CODE

# Find every BRIDGE-SIDE call site (module-level name == original hcp).
# Crucially we do NOT touch endplay.* — its internal per-card recursion must
# keep using the original, else our wrapper recurses into itself.
_sites = []
for _mod in list(sys.modules.values()):
    _mn = getattr(_mod, "__name__", "")
    if _mod is None or _mn.startswith("endplay") or _mn == "__main__":
        continue
    try:
        _d = vars(_mod)
    except TypeError:
        continue
    for _name, _val in list(_d.items()):
        if _val is _orig_hcp:
            _sites.append((_d, _name))


def _set_impl(fn):
    for d, name in _sites:
        d[name] = fn


print(f"patched {len(_sites)} bridge-side hcp call sites:")
for _d, _name in _sites:
    print(f"   {_d.get('__name__', '?')}.{_name}")

BASKET = [
    "1M_response_PASS_weak", "1m_response_PASS_weak", "1NT_response_3NT_natural",
    "1M_response_1NT_natural", "1M_response_soutien_3M", "1NT_response_PASS_weak",
]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40


def run(fn):
    _set_impl(fn)
    import random
    random.seed(12345)
    t0 = time.perf_counter()
    made = 0
    for code in BASKET:
        sc = SCENARIOS_BY_CODE[code]
        for _ in range(N):
            d = generate_scenario_deal(sc, dealer="S", max_attempts=50000)
            if d is not None:
                made += 1
    return time.perf_counter() - t0, made


# 1) redundancy ceiling (instrumented, no caching)
stats["calls"] = stats["hand_calls"] = 0
_seen.clear()
t_base, made = run(instrumented)
uniq = len(_seen)
print(f"=== workload: {len(BASKET)} scenarios x {N} deals = {made} deals ===")
print(f"hcp total calls   : {stats['calls']:,}")
print(f"hcp hand-calls    : {stats['hand_calls']:,}")
print(f"unique hands      : {uniq:,}")
if stats["hand_calls"]:
    hit = 1 - uniq / stats["hand_calls"]
    print(f"redundancy (hit ceiling on hand-calls): {hit*100:.1f}%")
print(f"baseline time     : {t_base:.2f}s")

# 2) end-to-end with memoization
_cache.clear()
t_memo, made2 = run(memoized)
print(f"memoized time     : {t_memo:.2f}s  ({made2} deals, cache size {len(_cache):,})")
if t_base:
    print(f"speedup           : {t_base/t_memo:.2f}x  ({(1-t_memo/t_base)*100:+.1f}% time)")
