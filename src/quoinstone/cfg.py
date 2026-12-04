"""Control-flow graphs of function bodies.

Each block holds a list of items. Conditions are split into their ``and``/``or``/``not``
atoms, so every branch edge carries one atomic test and the polarity in which it held.
Narrowing is applied on edges; joins happen where edges meet.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class Edge:
    target: int
    cond: ast.expr | None = None
    positive: bool = True
    kind: str = "normal"  # normal, true, false, loop, exception, break, continue, return


@dataclass
class Block:
    id: int
    label: str
    items: list[tuple[str, ast.AST]] = field(default_factory=list)
    succs: list[Edge] = field(default_factory=list)

    def lines(self) -> tuple[int, int] | None:
        nums: list[int] = []
        for _, node in self.items:
            line = getattr(node, "lineno", None)
            if line is None:
                continue
            nums.append(line)
            # compound statements stand for their header line only
            if not isinstance(node, ast.For | ast.AsyncFor | ast.ExceptHandler | ast.match_case):
                nums.append(getattr(node, "end_lineno", None) or line)
        return (min(nums), max(nums)) if nums else None


@dataclass
class CFG:
    blocks: list[Block]
    entry: int
    end: int  # reached by falling off the end of the body
    exit: int  # every return and the end lead here

    def preds(self) -> dict[int, list[tuple[int, Edge]]]:
        out: dict[int, list[tuple[int, Edge]]] = {b.id: [] for b in self.blocks}
        for b in self.blocks:
            for e in b.succs:
                out[e.target].append((b.id, e))
        return out

    def rpo(self) -> list[int]:
        seen: set[int] = set()
        order: list[int] = []
        stack: list[tuple[int, int]] = [(self.entry, 0)]
        seen.add(self.entry)
        while stack:
            bid, i = stack.pop()
            succs = self.blocks[bid].succs
            if i < len(succs):
                stack.append((bid, i + 1))
                t = succs[i].target
                if t not in seen:
                    seen.add(t)
                    stack.append((t, 0))
            else:
                order.append(bid)
        order.reverse()
        rest = [b.id for b in self.blocks if b.id not in seen]
        return order + rest


def const_truth(e: ast.expr) -> bool | None:
    if isinstance(e, ast.Constant) and isinstance(e.value, bool | int) and not isinstance(e.value, float):
        return bool(e.value)
    return None


class Builder:
    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self.loops: list[tuple[int, int]] = []  # (continue target, break target)
        self.handlers: list[list[int]] = []  # exception targets of enclosing try statements
        self.try_blocks: list[list[int]] = []
        self.exit = -1

    def new(self, label: str) -> int:
        b = Block(len(self.blocks), label)
        self.blocks.append(b)
        if self.try_blocks:
            self.try_blocks[-1].append(b.id)
        return b.id

    def edge(self, src: int, dst: int, cond: ast.expr | None = None, positive: bool = True, kind: str = "normal") -> None:
        self.blocks[src].succs.append(Edge(dst, cond, positive, kind))

    def build(self, body: list[ast.stmt]) -> CFG:
        entry = self.new("entry")
        self.exit = self.new("exit")
        end_block = self.new("end")
        last = self.stmts(body, entry)
        self.edge(last, end_block)
        self.edge(end_block, self.exit)
        return CFG(self.blocks, entry, end_block, self.exit)

    def stmts(self, body: list[ast.stmt], cur: int) -> int:
        for s in body:
            cur = self.stmt(s, cur)
        return cur

    def cond(self, e: ast.expr, cur: int, t: int, f: int) -> None:
        if isinstance(e, ast.BoolOp):
            for i, v in enumerate(e.values):
                if i == len(e.values) - 1:
                    self.cond(v, cur, t, f)
                else:
                    nxt = self.new("and" if isinstance(e.op, ast.And) else "or")
                    if isinstance(e.op, ast.And):
                        self.cond(v, cur, nxt, f)
                    else:
                        self.cond(v, cur, t, nxt)
                    cur = nxt
            return
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            self.cond(e.operand, cur, f, t)
            return
        self.blocks[cur].items.append(("test", e))
        truth = const_truth(e)
        if truth is not False:
            self.edge(cur, t, e, True, "true")
        if truth is not True:
            self.edge(cur, f, e, False, "false")

    def stmt(self, s: ast.stmt, cur: int) -> int:
        if isinstance(s, ast.If):
            then, other, after = self.new(f"if, line {s.lineno}"), self.new(f"else, line {s.lineno}"), self.new("join")
            self.cond(s.test, cur, then, other)
            self.edge(self.stmts(s.body, then), after)
            self.edge(self.stmts(s.orelse, other), after)
            return after
        if isinstance(s, ast.While):
            head, body, other, after = (self.new(f"while, line {s.lineno}"), self.new("loop body"), self.new("loop else"),
                                        self.new("after loop"))
            self.edge(cur, head)
            self.cond(s.test, head, body, other)
            self.loops.append((head, after))
            self.edge(self.stmts(s.body, body), head, kind="loop")
            self.loops.pop()
            self.edge(self.stmts(s.orelse, other), after)
            return after
        if isinstance(s, ast.For | ast.AsyncFor):
            self.blocks[cur].items.append(("for_iter", s))
            head, body, other, after = (self.new(f"for, line {s.lineno}"), self.new("loop body"), self.new("loop else"),
                                        self.new("after loop"))
            self.edge(cur, head)
            self.edge(head, body, kind="true")
            self.edge(head, other, kind="false")
            self.blocks[body].items.append(("for_next", s))
            self.loops.append((head, after))
            self.edge(self.stmts(s.body, body), head, kind="loop")
            self.loops.pop()
            self.edge(self.stmts(s.orelse, other), after)
            return after
        if isinstance(s, ast.Try | ast.TryStar):
            hblocks = [self.new(f"except, line {h.lineno}") for h in s.handlers]
            body_start = self.new(f"try, line {s.lineno}")
            self.edge(cur, body_start)
            for h in hblocks:
                self.edge(cur, h, kind="exception")
            self.try_blocks.append([])
            self.handlers.append(hblocks)
            end = self.stmts(s.body, body_start)
            self.handlers.pop()
            inside = self.try_blocks.pop() + [body_start]
            if self.try_blocks:
                self.try_blocks[-1].extend(inside)
            for b in inside:
                for h in hblocks:
                    if b != h:
                        self.edge(b, h, kind="exception")
            after = self.new("after try")
            fin = self.new("finally") if s.finalbody else after
            end = self.stmts(s.orelse, end)
            self.edge(end, fin)
            for h, node in zip(hblocks, s.handlers, strict=True):
                self.blocks[h].items.append(("except", node))
                self.edge(self.stmts(node.body, h), fin)
            if s.finalbody:
                self.edge(self.stmts(s.finalbody, fin), after)
            return after
        if isinstance(s, ast.With | ast.AsyncWith):
            for item in s.items:
                self.blocks[cur].items.append(("with", item))
            return self.stmts(s.body, cur)
        if isinstance(s, ast.Match):
            self.blocks[cur].items.append(("test", s.subject))
            after = self.new("after match")
            for case in s.cases:
                cb = self.new(f"case, line {case.pattern.lineno}")
                self.edge(cur, cb)
                self.blocks[cb].items.append(("case", case))
                self.edge(self.stmts(case.body, cb), after)
            self.edge(cur, after)
            return after
        if isinstance(s, ast.Return):
            self.blocks[cur].items.append(("stmt", s))
            self.edge(cur, self.exit, kind="return")
            return self.new("unreachable")
        if isinstance(s, ast.Raise):
            self.blocks[cur].items.append(("stmt", s))
            for h in (self.handlers[-1] if self.handlers else []):
                self.edge(cur, h, kind="exception")
            return self.new("unreachable")
        if isinstance(s, ast.Break | ast.Continue):
            if self.loops:
                cont, brk = self.loops[-1]
                self.edge(cur, brk if isinstance(s, ast.Break) else cont,
                          kind="break" if isinstance(s, ast.Break) else "continue")
            return self.new("unreachable")
        if isinstance(s, ast.Assert):
            ok, fail = self.new(f"assert passed, line {s.lineno}"), self.new("assert failed")
            self.cond(s.test, cur, ok, fail)
            for h in (self.handlers[-1] if self.handlers else []):
                self.edge(fail, h, kind="exception")
            if s.msg is not None:
                self.blocks[fail].items.append(("test", s.msg))
            return ok
        self.blocks[cur].items.append(("stmt", s))
        return cur


def build(body: list[ast.stmt]) -> CFG:
    return Builder().build(body)
