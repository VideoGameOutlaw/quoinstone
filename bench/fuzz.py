"""Soundness fuzzing.

For each seed: generate a well-typed program, check that Quoinstone accepts it, run it and
check that it never raises TypeError, then mutate each marked site in turn to an ill-typed
value and check that Quoinstone rejects the mutant for the right reason: an error on the
mutated line with the code the site's context checks (``assignment`` for an annotated or
plain assignment, ``arg-type`` for an argument, ``return-value`` for a return). A mutant
rejected only for some other reason counts as ``wrong_error``. A mutant that is accepted only counts as
excused when Quoinstone proved the site unreachable in the original program: no types were
recorded on its line, or it lies in a conditional-expression branch that narrowing ruled out
(unreachable code is not checked, as in mypy). Anything else is a miss.

    python bench/fuzz.py [--seeds N] [--every K]
"""

from __future__ import annotations

import argparse
import difflib
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from fuzzgen import generate, mutant, site_codes, site_count, strip  # noqa: E402

from quoinstone import check_source  # noqa: E402

RUNNER = """
import sys
progs = sys.stdin.read().split("\\n#####\\n")
type_errors = other = 0
for src in progs:
    try:
        exec(compile(src, "<generated>", "exec"), {"__name__": "__main__"})
    except TypeError as e:
        type_errors += 1
        print("TypeError:", e, file=sys.stderr)
    except Exception as e:
        other += 1
        print(type(e).__name__, e, file=sys.stderr)
print(type_errors, other)
"""


def changed_at(a: str, b: str) -> tuple[int, int]:
    """Line and 1-based column of the first difference."""
    for n, (x, y) in enumerate(zip(a.splitlines(), b.splitlines(), strict=False), 1):
        if x != y:
            col = next((i for i, (p, q) in enumerate(zip(x, y, strict=False)) if p != q), min(len(x), len(y)))
            return n, col + 1
    return 0, 0


def inside(pos: tuple[int, int], spans: list[tuple[int, int, int, int]]) -> bool:
    return any((l1, c1) <= pos < (l2, c2) for l1, c1, l2, c2 in spans)


def fuzz(seeds: range, every: int = 1, log: bool = True) -> dict[str, int]:
    stats = dict.fromkeys(["programs", "lines", "accepted", "type_errors", "other_exceptions", "mutants", "rejected",
                           "wrong_error", "unreachable", "missed"], 0)
    programs: list[str] = []
    for seed in seeds:
        src = generate(seed)
        prog = strip(src)
        programs.append(prog)
        stats["programs"] += 1
        stats["lines"] += prog.count("\n")
        res = check_source(prog)
        if not any(d.severity == "error" for d in res.diagnostics):
            stats["accepted"] += 1
        elif log:
            print(f"seed {seed}: well-typed program rejected:", *[d.to_text() for d in res.diagnostics], sep="\n  ")
        reached = {h.line for h in res.hovers.get("<string>", [])}
        for k in range(0, site_count(src), every):
            m = mutant(src, k)
            stats["mutants"] += 1
            line = changed_at(prog, m)[0]
            errors = [d for d in check_source(m).diagnostics if d.severity == "error"]
            if any(d.line == line and d.code in site_codes(src, k) for d in errors):
                stats["rejected"] += 1
            elif errors:
                stats["wrong_error"] += 1
                if log:
                    print(f"seed {seed} site {k}: expected {sorted(site_codes(src, k))} on line {line}, got:",
                          *[d.to_text() for d in errors], sep="\n  ")
            elif changed_at(prog, m)[0] not in reached or inside(changed_at(prog, m), res.unreachable.get("<string>", [])):
                stats["unreachable"] += 1
            else:
                stats["missed"] += 1
                if log:
                    diff = list(difflib.unified_diff(prog.splitlines(), m.splitlines(), lineterm="", n=0))[2:]
                    print(f"seed {seed} site {k}: mutant accepted:", *diff, sep="\n  ")
    run = subprocess.run([sys.executable, "-I", "-c", RUNNER], input="\n#####\n".join(programs), capture_output=True,
                         text=True, timeout=300)
    te, other = (int(x) for x in run.stdout.split())
    stats["type_errors"], stats["other_exceptions"] = te, other
    if log and run.stderr:
        print(run.stderr[:2000])
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    ap.add_argument("--every", type=int, default=1, help="mutate every k-th site")
    args = ap.parse_args()
    t = time.perf_counter()
    s = fuzz(range(args.seeds), args.every)
    for k, v in s.items():
        print(f"{k:18} {v}")
    print(f"{'seconds':18} {time.perf_counter() - t:.1f}")
    ok = s["accepted"] == s["programs"] and s["type_errors"] == 0 and s["other_exceptions"] == 0 \
        and s["missed"] == 0 and s["wrong_error"] == 0
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
