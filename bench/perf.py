"""Throughput on a generated corpus of about 50,000 lines.

    python bench/perf.py [--lines N] [--runs R]
"""

from __future__ import annotations

import argparse
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from fuzzgen import generate, strip  # noqa: E402

from quoinstone import check_paths  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines", type=int, default=50_000)
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as d:
        files: list[Path] = []
        total = 0
        seed = 0
        while total < args.lines:
            text = strip(generate(90_000 + seed, n_funcs=40))
            p = Path(d) / f"m{seed:04d}.py"
            p.write_text(text)
            files.append(p)
            total += text.count("\n")
            seed += 1
        times = []
        errors = 0
        for _ in range(args.runs):
            t = time.perf_counter()
            res = check_paths(files)
            times.append(time.perf_counter() - t)
            errors = sum(1 for x in res.diagnostics if x.severity == "error")
        best = min(times)
        print(f"python {platform.python_version()} on {platform.machine()}")
        print(f"{len(files)} files, {total} lines, {errors} errors reported (expected 0)")
        print("runs (s): " + ", ".join(f"{x:.2f}" for x in times))
        print(f"best: {best:.2f} s = {total / best:,.0f} lines/s")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
