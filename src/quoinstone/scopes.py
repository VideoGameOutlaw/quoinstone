"""What a function or module body binds, found in one walk of its syntax tree."""

from __future__ import annotations

import ast
from dataclasses import dataclass


@dataclass
class BodyInfo:
    names: set[str]
    nonlocals: set[str]
    generator: bool
    annotated: list[ast.AnnAssign]


def body_info(body: list[ast.stmt]) -> BodyInfo:
    """Names bound in a body, whether it yields, and its annotated assignments, from one walk.

    Nested functions, classes and lambdas are separate scopes (only a def's or class's own name is
    bound here); comprehensions too, except that an assignment expression inside one binds out here."""
    names: set[str] = set()
    nonlocals: set[str] = set()
    generator = False
    annotated: list[ast.AnnAssign] = []
    stack: list[ast.AST] = list(body)
    while stack:
        n = stack.pop()
        if isinstance(n, ast.Name):
            if not isinstance(n.ctx, ast.Load):
                names.add(n.id)
            continue
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(n.name)
            continue
        if isinstance(n, ast.Lambda):
            continue
        if isinstance(n, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
            names.update(w.target.id for w in ast.walk(n) if isinstance(w, ast.NamedExpr))
            continue
        if isinstance(n, ast.Yield | ast.YieldFrom):
            generator = True
        elif isinstance(n, ast.AnnAssign):
            annotated.append(n)
        elif isinstance(n, ast.Global | ast.Nonlocal):
            nonlocals.update(n.names)
        elif isinstance(n, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.Import | ast.ImportFrom):
            names.update(a.asname or a.name.split(".")[0] for a in n.names)
        for f in n._fields:
            v = getattr(n, f, None)
            if isinstance(v, list):
                stack.extend(x for x in v if isinstance(x, ast.AST))
            elif isinstance(v, ast.AST):
                stack.append(v)
    annotated.sort(key=lambda a: (a.lineno, a.col_offset))
    return BodyInfo(names - nonlocals, nonlocals, generator, annotated)
