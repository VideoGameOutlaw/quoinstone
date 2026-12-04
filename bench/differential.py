"""Differential testing against mypy.

Runs mypy (only if it is importable by the given interpreter; it is a dev-only oracle) and
Quoinstone over the same corpus: the conformance snippets, the examples, the small spot-check
programs in bench/spot_checks.txt, and generated programs plus their first mutants. Compares error lines and codes file by file and writes a
summary and every disagreement to bench/results/differential.json.

    python bench/differential.py [--mypy-python PATH] [--generated N]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from fuzzgen import generate, mutant, site_count, strip  # noqa: E402

from quoinstone import check_paths  # noqa: E402

LINE = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+):(?P<col>\d+): (?P<sev>error|note): (?P<msg>.*?)(?:  \[(?P<code>[a-z\-]+)\])?$")


def corpus(dest: Path, generated: int) -> list[Path]:
    files: list[Path] = []
    for src in sorted((ROOT / "tests" / "conformance").rglob("*.py")):
        if src.parent.name == "hm":
            continue  # HM mode has no mypy counterpart
        p = dest / f"c_{src.parent.name}_{src.stem}.py"
        shutil.copy(src, p)
        files.append(p)
    for src in sorted((ROOT / "examples").glob("*.py")):
        p = dest / f"e_{src.stem}.py"
        shutil.copy(src, p)
        files.append(p)
    for chunk in (ROOT / "bench" / "spot_checks.txt").read_text().split("\n#%% ")[1:]:
        name, _, body = chunk.partition("\n")
        p = dest / f"s_{name.strip()}.py"
        p.write_text(body)
        files.append(p)
    for seed in range(generated):
        text = generate(5000 + seed)
        p = dest / f"g_{seed:03d}.py"
        p.write_text(strip(text))
        files.append(p)
        if site_count(text):
            m = dest / f"m_{seed:03d}.py"
            m.write_text(mutant(text, (seed * 7) % site_count(text)))
            files.append(m)
    return files


def run_mypy(python: str, files: list[Path], cache: Path) -> dict[str, set[tuple[int, str]]]:
    cmd = [python, "-m", "mypy", "--check-untyped-defs", "--no-error-summary", "--show-error-codes",
           "--show-column-numbers", "--hide-error-context", "--no-pretty", "--python-version", "3.12",
           "--cache-dir", str(cache), "--follow-imports", "silent", *map(str, files)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out: dict[str, set[tuple[int, str]]] = {str(f): set() for f in files}
    for line in p.stdout.splitlines():
        m = LINE.match(line)
        if m and m.group("sev") == "error":
            out.setdefault(m.group("path"), set()).add((int(m.group("line")), m.group("code") or "misc"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mypy-python", default=sys.executable)
    ap.add_argument("--generated", type=int, default=100)
    args = ap.parse_args()
    probe = subprocess.run([args.mypy_python, "-m", "mypy", "--version"], capture_output=True, text=True)
    if probe.returncode != 0:
        print("mypy is not installed for", args.mypy_python, "- skipping the differential run")
        return 0
    version = probe.stdout.strip()
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        (work / "src").mkdir()
        files = corpus(work / "src", args.generated)
        theirs = run_mypy(args.mypy_python, files, work / "cache")
        res = check_paths(files)
        ours: dict[str, set[tuple[int, str]]] = {str(f): set() for f in files}
        for diag in res.diagnostics:
            if diag.severity == "error":
                ours[diag.path].add((diag.line, diag.code))
        both = same_line = only_mypy = only_ours = 0
        files_agree = 0
        disagreements = []
        codes: Counter[str] = Counter()
        for f in files:
            name = f.name
            a, b = ours[str(f)], theirs.get(str(f), set())
            if a == b:
                files_agree += 1
            both += len(a & b)
            a_lines, b_lines = {x[0] for x in a}, {x[0] for x in b}
            for line, code in sorted(a - b):
                if line in b_lines:
                    same_line += 1
                    kind = "same line, different code"
                else:
                    only_ours += 1
                    kind = "only quoinstone"
                codes[f"{kind}: {code}"] += 1
                text = f.read_text().splitlines()[line - 1].strip()
                disagreements.append({"file": name, "line": line, "kind": kind, "code": code,
                                      "mypy": sorted(c for ln, c in b if ln == line), "source": text})
            for line, code in sorted(b - a):
                if line in a_lines:
                    continue
                only_mypy += 1
                codes[f"only mypy: {code}"] += 1
                text = f.read_text().splitlines()[line - 1].strip()
                disagreements.append({"file": name, "line": line, "kind": "only mypy", "code": code, "source": text})
    total_mypy = sum(len(v) for v in theirs.values())
    summary = {
        "mypy": version, "files": len(files), "files_identical": files_agree,
        "mypy_errors": total_mypy, "quoinstone_errors": sum(len(v) for v in ours.values()),
        "agree_line_and_code": both, "same_line_other_code": same_line, "only_quoinstone": only_ours,
        "only_mypy": only_mypy, "by_kind_and_code": dict(sorted(codes.items())),
    }
    print(json.dumps(summary, indent=1))
    out = ROOT / "bench" / "results"
    out.mkdir(exist_ok=True)
    (out / "differential.json").write_text(json.dumps({"summary": summary, "disagreements": disagreements}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
