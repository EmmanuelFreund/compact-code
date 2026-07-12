"""Validate compact-code's token numbers against Claude's REAL tokenizer
(throwaway, larger sample). For each file: compact it, count normal & compact
with tiktoken o200k (the tool's proxy) and Claude's count_tokens, compare the
REDUCTION % and the absolute-count gap."""
import glob
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
from compact_code import compactor, tokens

LIB = r"C:\Users\Manu\AppData\Local\Programs\Python\Python312\Lib"
STDLIB = ["argparse", "textwrap", "calendar", "csv", "configparser", "dataclasses",
          "enum", "functools", "heapq", "queue", "statistics", "string", "tempfile",
          "typing", "pprint", "copy", "bisect", "random", "fractions", "contextlib",
          "gzip", "shutil", "traceback", "cmd", "getpass"]
POWERZ = glob.glob(r"C:\Users\Manu\Mianu\PowerZ\fundraise\scripts\gen_*.py")[:6]
FILES = [os.path.join(LIB, f + ".py") for f in STDLIB] + POWERZ


def main():
    rows = []
    tot = {"tn": 0, "tc": 0, "cn": 0, "cc": 0}
    for path in FILES:
        if not os.path.isfile(path):
            continue
        src = open(path, encoding="utf-8").read()
        try:
            comp = compactor.compact_source(src)
            cn = tokens.count_claude(src)
            cc = tokens.count_claude(comp)
        except Exception as e:
            print(f"SKIP {os.path.basename(path)}: {e}")
            continue
        tn, tc = tokens.count(src), tokens.count(comp)
        tot["tn"] += tn; tot["tc"] += tc; tot["cn"] += cn; tot["cc"] += cc
        tpct = (1 - tc / tn) * 100 if tn else 0
        cpct = (1 - cc / cn) * 100 if cn else 0
        rows.append({"f": os.path.basename(path), "tpct": tpct, "cpct": cpct,
                     "ratio": (cpct / tpct if tpct else 0), "abs": cn / tn if tn else 0})

    print(f"{'file':<22} {'tik%':>6} {'claude%':>8} {'ratio':>6} {'abs':>6}")
    for r in sorted(rows, key=lambda r: -r["cpct"]):
        print(f"{r['f']:<22} {r['tpct']:>5.1f}% {r['cpct']:>7.1f}% {r['ratio']:>5.2f}x {r['abs']:>5.2f}x")

    n = len(rows)
    Tpct = (1 - tot["tc"] / tot["tn"]) * 100
    Cpct = (1 - tot["cc"] / tot["cn"]) * 100
    ratios = [r["ratio"] for r in rows if r["tpct"] > 1]  # ignore ~0-gain files (noisy ratio)
    abss = [r["abs"] for r in rows]
    print("-" * 50)
    print(f"n = {n} files")
    print(f"aggregate density:  tiktoken -{Tpct:.1f}%  |  Claude -{Cpct:.1f}%  "
          f"(overall ratio {Cpct/Tpct:.2f}x)")
    print(f"per-file %-ratio (gain>1%): mean {statistics.mean(ratios):.2f}x  "
          f"median {statistics.median(ratios):.2f}x  min {min(ratios):.2f}x  max {max(ratios):.2f}x")
    print(f"absolute-count gap: Claude = {statistics.mean(abss):.2f}x tiktoken "
          f"(median {statistics.median(abss):.2f}x) — proxy under-counts code")


if __name__ == "__main__":
    main()
