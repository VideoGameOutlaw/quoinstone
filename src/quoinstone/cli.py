"""Command line: ``quoinstone check PATH...`` and ``quoinstone trace FILE``."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .driver import check_paths
from .trace import trace_json


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quoinstone", description="Static type checker for a subset of Python.")
    ap.add_argument("--version", action="version", version=f"quoinstone {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check files or directories")
    c.add_argument("paths", nargs="+", type=Path)
    c.add_argument("--json", action="store_true", help="print diagnostics as JSON")
    c.add_argument("--reveal", action="store_true", help="also print the inferred type of every name occurrence")
    c.add_argument("--hm", action="store_true", help="infer polymorphic signatures for fully unannotated functions")
    c.add_argument("--stats", action="store_true", help="print lines checked and time taken to stderr")
    t = sub.add_parser("trace", help="print diagnostics, inferred types and CFG narrowing states as JSON")
    t.add_argument("file", type=Path)
    t.add_argument("--hm", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "trace":
        if not args.file.is_file():
            print(f"quoinstone: no such file: {args.file}", file=sys.stderr)
            return 2
        res = check_paths([args.file], hm=args.hm, trace=True)
        print(json.dumps(trace_json(res, str(args.file)), indent=1))
        return 1 if any(d.severity == "error" for d in res.diagnostics) else 0

    for p in args.paths:
        if not p.exists():
            print(f"quoinstone: no such file or directory: {p}", file=sys.stderr)
            return 2
    start = time.perf_counter()
    res = check_paths(args.paths, hm=args.hm)
    elapsed = time.perf_counter() - start
    errors = [d for d in res.diagnostics if d.severity == "error"]
    if args.json:
        out: dict[str, object] = {
            "version": __version__,
            "files": res.files,
            "diagnostics": [d.to_json() for d in res.diagnostics],
            "summary": {"errors": len(errors), "notes": len(res.diagnostics) - len(errors), "files": len(res.files)},
        }
        if args.reveal:
            out["types"] = {p: [h.__dict__ for h in hs] for p, hs in res.hovers.items()}
        print(json.dumps(out, indent=1))
    else:
        for d in res.diagnostics:
            print(d.to_text())
        if args.reveal:
            for path, hs in res.hovers.items():
                for h in hs:
                    print(f"{path}:{h.line}:{h.column}: {h.name}: {h.type}")
        files = len(res.files)
        if errors:
            print(f"Found {len(errors)} error{'s' if len(errors) != 1 else ''} in "
                  f"{len({d.path for d in errors})} file{'s' if len({d.path for d in errors}) != 1 else ''} "
                  f"(checked {files} file{'s' if files != 1 else ''})")
        else:
            print(f"Success: no issues found in {files} file{'s' if files != 1 else ''}")
    if args.stats:
        rate = res.lines / elapsed if elapsed > 0 else 0.0
        print(f"{res.lines} lines in {elapsed:.2f} s ({rate:,.0f} lines/s)", file=sys.stderr)
    return 1 if errors else 0
