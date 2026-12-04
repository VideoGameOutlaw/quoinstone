"""The module driver: lazy checking of functions, return inference, overrides and results."""

from __future__ import annotations

import ast
import itertools
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .diagnostics import Diagnostic, apply_ignores, ignore_comments, span
from .semanal import FuncDef, Module, Program, Scope, Symbol, _decorator_name
from .subtype import is_subtype, member_type
from .types import ANY, NEVER, CallableType, ClassInfo, Instance, Member, Overloaded, Type

if TYPE_CHECKING:
    from .checker import FunctionChecker, FunctionTrace
    from .scopes import BodyInfo

MAX_EXPANSIONS = 16
DEEP_RECURSION = 60_000
DEEP_STACK = 512 * 1024 * 1024  # virtual size of the checking thread's stack; pages are touched only as needed


@dataclass
class Hover:
    line: int
    column: int
    end_line: int
    end_column: int
    name: str
    type: str


@dataclass
class Result:
    diagnostics: list[Diagnostic]
    hovers: dict[str, list[Hover]] = field(default_factory=dict)
    traces: dict[str, list[FunctionTrace]] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    lines: int = 0
    unreachable: dict[str, list[tuple[int, int, int, int]]] = field(default_factory=dict)


class Context:
    def __init__(self, prog: Program, hm: bool = False, trace: bool = False) -> None:
        self.prog = prog
        self.hm = hm
        self.want_trace = trace
        self.module_checkers: dict[str, FunctionChecker] = {}
        self.done: dict[int, Type] = {}
        self.in_progress: set[int] = set()
        self.for_elems: dict[int, Type] = {}
        self.diags: list[Diagnostic] = []
        self.hovers: dict[str, dict[tuple[int, int], Hover]] = {}
        self.traces: dict[str, list[FunctionTrace]] = {}
        self.unreachable: dict[str, list[tuple[int, int, int, int]]] = {}
        self.bodies: dict[int, BodyInfo] = {}

    # ------------------------------------------------------------ recording

    def record(self, mod: Module, node: ast.AST, t: Type) -> None:
        line, col, eline, ecol = span(mod.lines, node)
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
        self.hovers.setdefault(mod.path, {})[(line, col)] = Hover(line, col, eline, ecol, name, str(t))

    def body_info(self, body: list[ast.stmt]) -> BodyInfo:
        key = id(body[0]) if body else 0
        info = self.bodies.get(key)
        if info is None:
            from .scopes import body_info
            info = self.bodies[key] = body_info(body)
        return info

    def mark_unreachable(self, mod: Module, node: ast.AST) -> None:
        """Remember an expression that is skipped because narrowing proved it cannot run."""
        self.unreachable.setdefault(mod.path, []).append(span(mod.lines, node))

    # ------------------------------------------------------------ lazy checks

    def check_function(self, mod: Module, fn: FuncDef, cls: ClassInfo | None,
                       outer: FunctionChecker | None) -> Type:
        key = id(fn)
        if key in self.done:
            return self.done[key]
        if key in self.in_progress:
            return NEVER  # a recursive call contributes nothing to the inferred return type
        self.in_progress.add(key)
        from .checker import FunctionChecker

        try:
            tvars = {} if outer is None or outer.sig is None else {v.name: v for v in outer.sig.type_vars}
            if cls is not None:
                tvars.update({v.name: v for v in cls.type_vars})
            sig, pending = self.prog.signature(fn, Scope(self.prog, mod, tvars, cls), cls, body=True)
            sym = mod.symbols.get(fn.name) if cls is None and outer is None else None
            if sym is not None and sym.node is fn and isinstance(sym.type, CallableType) and sym.hm:
                sig, pending = sym.type, False
            constrained = [v for v in sig.type_vars if v.values]
            envs: list[dict[int, Type]] = [{}]
            if constrained:
                combos = itertools.islice(itertools.product(*[v.values for v in constrained]), MAX_EXPANSIONS)
                envs = [{v.id: val for v, val in zip(constrained, combo, strict=True)} for combo in combos]
            rets: list[Type] = []
            seen: set[tuple[int, int, str]] = set()
            for n, env in enumerate(envs):
                ck = FunctionChecker(self, mod, fn, cls, outer, sig, pending, env or None, record=n == 0)
                rets.append(ck.run())
                for d in ck.diags:
                    k = (d.line, d.column, d.message)
                    if k not in seen:
                        seen.add(k)
                        self.diags.append(d)
                if n == 0 and ck.trace is not None and self.want_trace:
                    self.traces.setdefault(mod.path, []).append(ck.trace)
            ret = rets[0] if len(rets) == 1 or not pending else ANY
            self.done[key] = ret
            return ret
        finally:
            self.in_progress.discard(key)

    def ensure_symbol(self, sym: Symbol, mod: Module) -> None:
        if not sym.pending or not isinstance(sym.node, FuncDef):
            return
        home = self._module_of(sym.node, mod)
        if id(sym.node) in self.in_progress:
            return
        ret = self.check_function(home, sym.node, None, None)
        t = sym.type
        if isinstance(t, CallableType):
            sym.type = CallableType(t.params, ret, t.type_vars, t.name, t.any_params)
        sym.pending = False

    def _module_of(self, node: ast.AST, default: Module) -> Module:
        for m in self.prog.modules.values():
            if m.tree is not None and not m.is_stub and node in m.tree.body:
                return m
        return default

    def ensure_member(self, owner: ClassInfo, m: Member) -> None:
        if not m.pending:
            return
        mod = self.prog.modules.get(owner.module)
        if mod is None or not isinstance(m.node, FuncDef):
            m.pending = False
            return
        fn = m.node
        if id(fn) in self.in_progress:
            return
        if m.kind == "attr":
            self.check_function(mod, fn, owner, None)
            if m.pending:  # the method never assigned it on a reachable path
                m.pending = False
                m.type = ANY
            return
        ret = self.check_function(mod, fn, owner, None)
        if isinstance(m.type, CallableType):
            t = m.type
            m.type = CallableType(t.params, ret, t.type_vars, t.name, t.any_params)
        m.pending = False

    def abstract_ok(self, cls: ClassInfo | None, fn: FuncDef) -> bool:
        """Placeholder bodies are fine in protocols, abstract methods and overload items."""
        names = {_decorator_name(d) for d in fn.decorator_list}
        return bool(names & {"abstractmethod", "overload"}) or (cls is not None and cls.is_protocol)

    def check_overload_order(self, mod: Module, defs: list[FuncDef], t: Type) -> None:
        if not isinstance(t, Overloaded):
            return
        from .overloads import _more_specific
        items = t.items
        nodes = [d for d in defs if any(_decorator_name(x) == "overload" for x in d.decorator_list)]
        for j in range(1, len(items)):
            for i in range(j):
                a, b = items[i], items[j]
                if len(a.params) == len(b.params) and _more_specific(b, a) and j < len(nodes):
                    line, col, _, _ = span(mod.lines, nodes[j])
                    self.diags.append(Diagnostic(mod.path, line, col, line, col + 4 + len(nodes[j].name), "error",
                                                 "overload-cannot-match",
                                                 f"Overloaded function signature {j + 1} will never be matched: signature "
                                                 f"{i + 1}'s parameter type(s) are the same or broader",
                                                 "put the more specific overload first"))
                    break

    def nested_signature(self, fn: FuncDef, outer: FunctionChecker) -> Type:
        tvars = {v.name: v for v in outer.sig.type_vars} if outer.sig is not None else {}
        sig, pending = self.prog.signature(fn, Scope(self.prog, outer.mod, tvars, None), None)
        ret = self.check_function(outer.mod, fn, None, outer)
        if pending:
            return CallableType(sig.params, ret, sig.type_vars, sig.name)
        return sig

    def check_class_body(self, mod: Module, node: ast.ClassDef, modck: FunctionChecker) -> None:
        sym = mod.symbols.get(node.name)
        info = sym.info if sym is not None else None
        if info is None:
            return
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and stmt.value is not None and isinstance(stmt.target, ast.Name):
                m = info.members.get(stmt.target.id)
                want = m.type if m is not None else (info.typeddict or {}).get(stmt.target.id, ANY)
                modck.check_against(stmt.value, want, "assignment",
                                    "Incompatible types in assignment (expression has type {got}, variable has type {want})")

    # ------------------------------------------------------------ modules

    def check_module(self, mod: Module) -> None:
        if mod.tree is None:
            return
        from .checker import FunctionChecker

        if self.hm:
            from .hm import infer_module
            infer_module(self.prog, mod)
        modck = FunctionChecker(self, mod, None, None, None, None, False)
        self.module_checkers[mod.name] = modck
        modck.run()
        self.diags.extend(modck.diags)
        if modck.trace is not None and self.want_trace:
            self.traces.setdefault(mod.path, []).insert(0, modck.trace)
        groups: dict[str, list[FuncDef]] = {}
        for stmt in mod.tree.body:
            if isinstance(stmt, FuncDef):
                groups.setdefault(stmt.name, []).append(stmt)
        for name, defs in groups.items():
            sym = mod.symbols.get(name)
            if sym is not None and len(defs) > 1:
                self.check_overload_order(mod, defs, sym.type)
        for stmt in mod.tree.body:
            if isinstance(stmt, FuncDef):
                self._check_def(mod, stmt, None)
            elif isinstance(stmt, ast.ClassDef):
                sym = mod.symbols.get(stmt.name)
                info = sym.info if sym is not None else None
                if info is None:
                    continue
                for m in info.members.values():
                    self.ensure_member(info, m)
                for sub in stmt.body:
                    if isinstance(sub, FuncDef):
                        self._check_def(mod, sub, info)
                self.check_overrides(mod, stmt, info)

    def _check_def(self, mod: Module, fn: FuncDef, cls: ClassInfo | None) -> None:
        if mod.is_stub:
            return
        if any(_decorator_name(d) == "overload" for d in fn.decorator_list):
            return
        if cls is not None and cls.is_protocol:
            return
        self.check_function(mod, fn, cls, None)
        if cls is None:
            sym = mod.symbols.get(fn.name)
            if sym is not None and sym.node is fn:
                self.ensure_symbol(sym, mod)

    def check_overrides(self, mod: Module, node: ast.ClassDef, info: ClassInfo) -> None:
        me = Instance(info, tuple(info.type_vars))
        for name, m in info.members.items():
            if m.kind not in ("method", "classmethod", "staticmethod") or name in ("__init__", "__new__", "__init_subclass__"):
                continue
            if name.startswith("__") and not name.endswith("__"):
                continue
            for base in info.mro()[1:]:
                bm = base.members.get(name)
                if bm is None:
                    continue
                if base.name == "object" and base.module == "builtins" and name in ("__eq__", "__ne__", "__hash__"):
                    break
                mine = member_type(me, name)
                theirs = _base_member(me, base, name)
                if mine is None or theirs is None:
                    break
                if isinstance(mine[0], CallableType | Overloaded) and isinstance(theirs, CallableType | Overloaded) \
                        and not is_subtype(mine[0], theirs):
                    where = m.node if isinstance(m.node, FuncDef) else node
                    line, col, eline, ecol = span(mod.lines, where)
                    self.diags.append(Diagnostic(mod.path, line, col, line, col + 4 + len(name), "error", "override",
                                                 f'Signature of "{name}" incompatible with supertype "{base.name}"',
                                                 f"superclass: {theirs}; subclass: {mine[0]}"))
                break

    def result(self) -> Result:
        out: list[Diagnostic] = list(self.prog.diags) + self.diags
        by_path: dict[str, list[Diagnostic]] = {}
        for d in out:
            by_path.setdefault(d.path, []).append(d)
        final: list[Diagnostic] = []
        for path, ds in by_path.items():
            mod = next((m for m in self.prog.modules.values() if m.path == path), None)
            uniq = list(dict.fromkeys(ds))
            final.extend(apply_ignores(uniq, ignore_comments(mod.source)) if mod else uniq)
        final.sort(key=Diagnostic.sort_key)
        hovers = {p: sorted(h.values(), key=lambda x: (x.line, x.column)) for p, h in self.hovers.items()}
        return Result(final, hovers, self.traces, unreachable=self.unreachable)


def _base_member(me: Instance, base: ClassInfo, name: str) -> Type | None:
    from .subtype import map_to_supertype
    mapped = map_to_supertype(me, base)
    if mapped is None:
        return None
    r = member_type(mapped, name)
    return r[0] if r is not None else None


def _deep(fn: Callable[[], Result]) -> Result:
    """Run ``fn`` on a thread with a large stack and recursion limit: the checker recurses over the syntax tree."""
    out: list[Result] = []
    failed: list[BaseException] = []

    def run() -> None:
        old = sys.getrecursionlimit()
        sys.setrecursionlimit(max(old, DEEP_RECURSION))
        try:
            out.append(fn())
        except BaseException as e:  # re-raised on the calling thread
            failed.append(e)
        finally:
            sys.setrecursionlimit(old)

    old_size = threading.stack_size(DEEP_STACK)
    try:
        t = threading.Thread(target=run, name="quoinstone", daemon=True)
        t.start()
        t.join()
    finally:
        threading.stack_size(old_size)
    if failed:
        raise failed[0]
    return out[0]


def _check_module(ctx: Context, mod: Module) -> None:
    try:
        ctx.check_module(mod)
    except RecursionError:
        ctx.diags.append(Diagnostic(mod.path, 1, 1, 1, 2, "error", "misc",
                                    "the file is nested too deeply to check"))


def check_paths(paths: list[Path], hm: bool = False, trace: bool = False) -> Result:
    """Check Python files (directories are searched recursively for ``*.py``)."""
    return _deep(lambda: _check_paths(paths, hm, trace))


def _check_paths(paths: list[Path], hm: bool, trace: bool) -> Result:
    files: list[Path] = []
    roots: dict[Path, Path] = {}
    for p in paths:
        if p.is_dir():
            for f in sorted(p.rglob("*.py")):
                files.append(f)
                roots[f] = p
        else:
            files.append(p)
            roots[p] = p.parent
    prog = Program()
    names: dict[Path, str] = {}
    for f in files:
        rel = f.relative_to(roots[f]).with_suffix("")
        parts = list(rel.parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        name = ".".join(parts) or f.stem
        names[f] = name
        prog.sources.setdefault(name, f)
    ctx = Context(prog, hm=hm, trace=trace)
    lines = 0
    for f in files:
        mod = prog.load_source(names[f], f, str(f))
        lines += len(mod.lines)
    for f in files:
        _check_module(ctx, prog.modules[names[f]])
    res = ctx.result()
    res.files = [str(f) for f in files]
    res.lines = lines
    return res


def check_source(source: str, path: str = "<string>", hm: bool = False, trace: bool = False) -> Result:
    return _deep(lambda: _check_source(source, path, hm, trace))


def _check_source(source: str, path: str, hm: bool, trace: bool) -> Result:
    prog = Program()
    mod = prog.load_text("__main__", source, path)
    ctx = Context(prog, hm=hm, trace=trace)
    if mod.tree is not None:
        _check_module(ctx, mod)
    res = ctx.result()
    res.files = [path]
    res.lines = len(mod.lines)
    return res
