"""Inline expectations used by the conformance suite.

``# E: code`` (or ``# E: a, b``) at the end of a line expects those error codes on that line;
``# R: type`` expects ``reveal_type`` on that line to print exactly that type. Every other
line must be clean.
"""

from __future__ import annotations

import re
from pathlib import Path

from quoinstone import check_paths

_E = re.compile(r"#\s*E:\s*([a-z\-, ]+)")
_R = re.compile(r"#\s*R:\s*(.+?)\s*$")


def expected(src: str) -> tuple[set[tuple[int, str]], set[tuple[int, str]]]:
    errors: set[tuple[int, str]] = set()
    reveals: set[tuple[int, str]] = set()
    for n, line in enumerate(src.splitlines(), 1):
        m = _E.search(line)
        if m:
            for code in m.group(1).split(","):
                errors.add((n, code.strip()))
        m = _R.search(line)
        if m:
            reveals.add((n, m.group(1)))
    return errors, reveals


def actual(path: Path, hm: bool = False) -> tuple[set[tuple[int, str]], set[tuple[int, str]], list[str]]:
    res = check_paths([path], hm=hm)
    errors = {(d.line, d.code) for d in res.diagnostics if d.severity == "error"}
    reveals = set()
    for d in res.diagnostics:
        if d.severity == "note" and d.message.startswith("Revealed type is"):
            reveals.add((d.line, d.message[len('Revealed type is "'):-1]))
    return errors, reveals, [d.to_text() for d in res.diagnostics]


def cases() -> list[Path]:
    return sorted((Path(__file__).parent / "conformance").rglob("*.py"))


def count_expectations() -> int:
    total = 0
    for p in cases():
        e, r = expected(p.read_text())
        total += len(e) + len(r)
    return total
