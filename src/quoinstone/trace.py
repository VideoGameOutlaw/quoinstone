"""JSON traces: diagnostics, inferred types at each name, and the narrowing state of every CFG block."""

from __future__ import annotations

import ast

from .driver import Result


def _items(block_items: list[tuple[str, ast.AST]]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for kind, node in block_items:
        if kind == "for_iter" and isinstance(node, ast.For):
            text = f"iter({ast.unparse(node.iter)})"
        elif kind == "for_next" and isinstance(node, ast.For):
            text = f"{ast.unparse(node.target)} = next(...)"
        elif kind == "except" and isinstance(node, ast.ExceptHandler):
            text = "except " + (ast.unparse(node.type) if node.type else "") + (f" as {node.name}" if node.name else "")
        elif kind == "with" and isinstance(node, ast.withitem):
            text = "with " + ast.unparse(node.context_expr)
        elif kind == "case" and isinstance(node, ast.match_case):
            text = "case " + ast.unparse(node.pattern)
        elif kind == "test":
            text = "test " + ast.unparse(node)
        elif isinstance(node, ast.FunctionDef | ast.ClassDef):
            text = f"{'def' if isinstance(node, ast.FunctionDef) else 'class'} {node.name}"
        else:
            text = ast.unparse(node).split("\n")[0]
        out.append({"kind": kind, "line": getattr(node, "lineno", None), "text": text})
    return out


def trace_json(res: Result, path: str) -> dict[str, object]:
    functions = []
    for tr in res.traces.get(path, []):
        names = sorted({k for st in tr.states.values() if st for k in st})
        blocks = []
        for b in tr.cfg.blocks:
            st = tr.states.get(b.id)
            if st is None and not b.items and b.label == "unreachable":
                continue
            blocks.append({
                "id": b.id, "label": b.label, "lines": b.lines(), "items": _items(b.items),
                "state": None if st is None else {k: str(st[k]) for k in names if k in st},
            })
        kept = {b["id"] for b in blocks}
        edges = []
        for b in tr.cfg.blocks:
            if b.id not in kept:
                continue
            for e in b.succs:
                if e.target not in kept:
                    continue
                es = tr.edge_states.get((b.id, e.target))
                edges.append({
                    "from": b.id, "to": e.target, "kind": e.kind,
                    "cond": ast.unparse(e.cond) if e.cond is not None else None, "positive": e.positive,
                    "state": None if es is None else {k: str(es[k]) for k in names if k in es},
                })
        functions.append({"name": tr.name, "line": tr.line, "entry": tr.cfg.entry, "blocks": blocks, "edges": edges})
    return {
        "path": path,
        "diagnostics": [d.to_json() for d in res.diagnostics if d.path == path],
        "hovers": [h.__dict__ for h in res.hovers.get(path, [])],
        "functions": functions,
    }
