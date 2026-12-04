"""Plant known bugs one at a time in a copy of the source and check that the tests catch each.

    python bench/planted_bugs.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BUGS = [
    ("narrowing is not reset after an assignment", "checker.py",
     "                self.state[target.id] = self.narrow_on_assign(want, t)\n",
     "                self.state[target.id] = self.state.get(target.id) or self.narrow_on_assign(want, t)\n"),
    ("the join of two branch states drops the incoming member", "narrow.py",
     "        out[k] = simplify_union([out[k], v]) if k in out and out[k] != v else v\n",
     "        out[k] = out[k] if k in out else v\n"),
    ("a TypeVar bound is ignored", "subtype.py",
     "        elif not is_subtype(sol, v.upper_bound):\n",
     "        elif False:\n"),
    ("a Protocol check ignores method signatures", "subtype.py",
     "            if not is_subtype(have[0], want[0]):\n                return False\n",
     "            pass\n"),
    ("overload resolution picks the first match instead of the best", "overloads.py",
     "        for cand in matches:\n"
     "            if all(other is cand or _more_specific(cand, other) for other in matches):\n"
     "                return cand\n",
     ""),
]


def run_tests(where: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                           "tests/test_conformance.py", "tests/test_types.py"],
                          cwd=where, capture_output=True, text=True, timeout=600)


def main() -> int:
    caught = 0
    with tempfile.TemporaryDirectory() as d:
        base = Path(d) / "clean"
        shutil.copytree(ROOT, base, ignore=shutil.ignore_patterns("web", ".git", "__pycache__", "*.egg-info", ".*cache"))
        clean = run_tests(base)
        if clean.returncode != 0:
            print("the unmodified copy fails its tests:\n" + clean.stdout[-2000:])
            return 1
        for i, (what, file, old, new) in enumerate(BUGS, 1):
            work = Path(d) / f"bug{i}"
            shutil.copytree(base, work)
            path = work / "src" / "quoinstone" / file
            text = path.read_text()
            if text.count(old) != 1:
                print(f"{i}. {what}: the planting site was not found exactly once in {file}")
                return 1
            path.write_text(text.replace(old, new))
            res = run_tests(work)
            failed = [ln for ln in res.stdout.splitlines() if ln.startswith("FAILED")]
            ok = res.returncode != 0
            caught += ok
            print(f"{i}. {what}: {'caught' if ok else 'NOT CAUGHT'}" + (f" by {failed[0][7:]}" if failed else ""))
    print(f"{caught}/{len(BUGS)} planted bugs caught")
    return 0 if caught == len(BUGS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
