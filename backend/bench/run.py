"""Benchmark ESP32 round trips before and after the "Reduce latency" commit (ba140f8).

Pulls backend/esp32.py from both commits with `git show`, runs harness.py on each at several
tab counts, writes results.jsonl next to this file, and prints the comparison tables.

Run from backend/ so the locked `requests` is used:
    uv run python bench/run.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--before", default="ba140f8^", help="git revision without the latency work")
ap.add_argument("--after", default="ba140f8", help="git revision with the latency work")
ap.add_argument("--clients", default="1,2,3,5,10")
ap.add_argument("--seconds", type=float, default=20.0)
args = ap.parse_args()

# (version, poll interval): the same 500 ms poll for both, plus the 2 s poll the UI used before
RUNS = [("before", 0.5), ("after", 0.5), ("before", 2.0)]


def run_all(code: dict[str, Path]) -> list[dict]:
    rows = []
    for n in [int(c) for c in args.clients.split(",")]:
        for version, interval in RUNS:
            out = subprocess.run(
                [sys.executable, str(HERE / "harness.py"), "--code", str(code[version]),
                 "--clients", str(n), "--interval", str(interval), "--seconds", str(args.seconds)],
                check=True, capture_output=True, text=True,
            ).stdout
            row = {"version": version, **json.loads(out)}
            print(json.dumps(row), flush=True)
            rows.append(row)
    return rows


def rate(r: dict, k: str) -> float:
    return r[k] / r["seconds"]


def cut(b: float, a: float) -> str:
    return f"{(1 - a / b) * 100:.1f}%" if b else "n/a"


def report(rows: list[dict]) -> None:
    by = {(r["version"], r["clients"], r["interval"]): r for r in rows}
    tabs = sorted({r["clients"] for r in rows})
    print("\nSame 500 ms poll for both (per second)")
    print("| Tabs | Before req / conn / lookups | After req / conn / lookups "
          "| Fewer requests | Fewer requests + handshakes | Fewer incl. lookups |")
    print("|---|---|---|---|---|---|")
    for n in tabs:
        b, a = by[("before", n, 0.5)], by[("after", n, 0.5)]
        bq, bc, bl = (rate(b, k) for k in ("requests", "connections", "lookups"))
        aq, ac, al = (rate(a, k) for k in ("requests", "connections", "lookups"))
        print(f"| {n} | {bq:.2f} / {bc:.2f} / {bl:.2f} | {aq:.2f} / {ac:.2f} / {al:.2f} "
              f"| {cut(bq, aq)} | {cut(bq + bc, aq + ac)} | {cut(bq + bc + bl, aq + ac + al)} |")
    print("\nAs shipped: before polled every 2 s, after every 500 ms (device requests per second)")
    print("| Tabs | Before (2 s poll) | After (500 ms poll) |")
    print("|---|---|---|")
    for n in tabs:
        print(f"| {n} | {rate(by[('before', n, 2.0)], 'requests'):.2f} "
              f"| {rate(by[('after', n, 0.5)], 'requests'):.2f} |")


with tempfile.TemporaryDirectory() as tmp:
    code = {}
    for version, rev in (("before", args.before), ("after", args.after)):
        src = subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:backend/esp32.py"],
                             check=True, capture_output=True, text=True, encoding="utf-8").stdout
        code[version] = Path(tmp) / version / "esp32.py"
        code[version].parent.mkdir()
        code[version].write_text(src, encoding="utf-8")
    results = run_all(code)

(HERE / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in results), encoding="utf-8")
report(results)
