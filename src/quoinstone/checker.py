"""Function bodies: dataflow over the control-flow graph, statements, and the module driver."""

from __future__ import annotations

import ast
import difflib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import cfg as cfgmod
from . import subtype
from .diagnostics import Diagnostic, span
from .expr import ExprChecker, q
from .narrow import NarrowingChecker, State, join_states
from .semanal import FuncDef, Module, Scope, Symbol
from .subtype import SELF_ID, is_subtype, member_type, named, simplify_union
from .types import (
    ANY,
    DELETED,
    NEVER,
    AnyType,
    CallableType,
    ClassInfo,
    DeletedType,
    Instance,
    LiteralType,
    ModuleType,
    NeverType,
    Param,
    TupleType,
    Type,
    TypedDictType,
    TypeType,
    TypeVarType,
    UnionType,
    fresh_id,
    is_none,
    items_of,
    make_union,
    substitute,
    type_var_ids,
    widen,
)

MAX_VISITS = 12

if TYPE_CHECKING:
    from .driver import Context


@dataclass
class FunctionTrace:
    name: str
    line: int
    cfg: cfgmod.CFG
    states: dict[int, State | None] = field(default_factory=dict)
    edge_states: dict[tuple[int, int], State | None] = field(default_factory=dict)


def _trivial_body(body: list[ast.stmt]) -> bool:
    """A placeholder body: only ``pass``, ``...`` and docstrings."""
    return all(isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in body)


class FunctionChecker(ExprChecker, NarrowingChecker):
    def __init__(self, ctx: Context, mod: Module, fn: FuncDef | None, cls: ClassInfo | None,
                 outer: FunctionChecker | None, sig: CallableType | None, ret_pending: bool,
                 tv_env: dict[int, Type] | None = None, record: bool = True) -> None:
        self.ctx = ctx
        self.prog = ctx.prog
        self.mod = mod
        self.fn = fn
        self.cls = cls
        self.outer = outer
        if sig is not None and cls is not None:
            # Inside its own class, Self is a rigid type variable bounded by the class, so that
            # ``return Node()`` is rejected where ``Self`` is promised (a subclass may be calling).
            tv_env = dict(tv_env or {})
            me = Instance(cls, tuple(cls.type_vars))
            if SELF_ID in type_var_ids(sig):
                self_tv = TypeVarType("Self", fresh_id(), me)
                tv_env[SELF_ID] = self_tv
                sig = _self_param(sig, fn, me, self_tv)
            else:
                tv_env[SELF_ID] = me
        if sig is not None and tv_env:
            sub = substitute(sig, tv_env)
            assert isinstance(sub, CallableType)
            sig = sub
        self.sig: CallableType | None = sig
        self.ret_pending = ret_pending
        self.reporting = False
        self.recording = record
        self.quiet = 0
        self.quiet_errors = 0
        self.state: State | None = {}
        self.declared: dict[str, Type] = {}
        self.partial_none: set[str] = set()
        self.returns: list[tuple[int, int, Type]] = []
        self.yields: list[Type] = []
        self.diags: list[Diagnostic] = []
        body = fn.body if fn is not None else (mod.tree.body if mod.tree else [])
        self.body = body
        info = ctx.body_info(body)
        self.locals, self.nonlocals = set(info.names), info.nonlocals
        self.is_generator = fn is not None and info.generator
        self.annotated = info.annotated
        if fn is not None:
            a = fn.args
            for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]:
                self.locals.add(arg.arg)
        self.trace: FunctionTrace | None = None
        self.fresh_binding = False

    # ------------------------------------------------------------ reporting

    def error_count(self) -> int:
        return self.quiet_errors + len(self.diags)

    def err(self, node: ast.AST, code: str, msg: str, suggestion: str | None = None) -> None:
        if self.quiet:
            self.quiet_errors += 1
            return
        if not self.reporting:
            return
        line, col, eline, ecol = span(self.mod.lines, node)
        self.diags.append(Diagnostic(self.mod.path, line, col, eline, ecol, "error", code, msg, suggestion))

    def note(self, node: ast.AST, msg: str) -> None:
        if self.reporting and not self.quiet:
            line, col, eline, ecol = span(self.mod.lines, node)
            self.diags.append(Diagnostic(self.mod.path, line, col, eline, ecol, "note", "note", msg))

    def record(self, node: ast.AST, t: Type) -> None:
        if self.reporting and self.recording and not self.quiet:
            self.ctx.record(self.mod, node, t)

    # ------------------------------------------------------------ names

    def name_type(self, e: ast.Name) -> Type:
        name = e.id
        if name in self.locals:
            if self.state is not None and name in self.state:
                if isinstance(self.state[name], DeletedType):
                    self.err(e, "misc", f'Trying to read deleted variable "{name}"')
                    return ANY
                return self.state[name]
            if name in self.declared:
                return self.declared[name]
            if self.fn is None:
                sym = self.mod.symbols.get(name)
                if sym is not None:
                    return self.symbol_type(sym)
            return ANY
        t = self.lookup_outer(name)
        if t is not None:
            return t
        self.err(e, "name-defined", f'Name "{name}" is not defined', self.suggest_name(name))
        return ANY

    def suggest_name(self, name: str) -> str | None:
        pool = set(self.locals) | set(self.mod.symbols) | {n for n in self.prog.builtins.symbols if not n.startswith("_")}
        close = difflib.get_close_matches(name, sorted(pool), n=1)
        return f'did you mean "{close[0]}"?' if close else None

    def lookup_outer(self, name: str) -> Type | None:
        o = self.outer
        while o is not None:
            if name in o.locals and o.fn is not None:
                return o.declared.get(name, ANY)
            o = o.outer
        modck = self.ctx.module_checkers.get(self.mod.name)
        sym = self.mod.symbols.get(name)
        if sym is not None and sym.kind == "var" and not sym.declared and modck is not None:
            return modck.declared.get(name, ANY)
        if sym is None and modck is not None and name in modck.declared:
            return modck.declared[name]
        if sym is None:
            sym = self.prog.lookup(self.mod, name)
        if sym is None:
            return None
        return self.symbol_type(sym)

    def symbol_type(self, sym: Symbol) -> Type:
        if sym.kind == "func" and sym.pending:
            self.ctx.ensure_symbol(sym, self.mod)
            if sym.pending and isinstance(sym.type, CallableType):  # recursive call during inference
                t = sym.type
                return CallableType(t.params, NEVER, t.type_vars, t.name)
        if sym.kind == "special":
            return ModuleType("special:" + sym.target)
        if sym.kind in ("typevar", "alias"):
            return TypeType(sym.type) if sym.kind == "alias" else ANY
        return sym.type

    # ------------------------------------------------------------ special calls

    def special_call(self, e: ast.Call, expected: Type | None) -> Type | None:
        f = e.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        if name is None:
            return None
        if isinstance(f, ast.Name) and ((f.id in self.locals and self.fn is not None) or self.prog.lookup(self.mod, f.id) is None):
            if name not in ("reveal_type", "super"):
                return None
        sym = self.prog.lookup(self.mod, name) if isinstance(f, ast.Name) else None
        special = sym.target if sym is not None and sym.kind == "special" else None
        if isinstance(f, ast.Attribute):
            base = f.value
            if isinstance(base, ast.Name):
                bsym = self.prog.lookup(self.mod, base.id)
                if bsym is not None and bsym.kind == "module" and bsym.target in ("typing", "typing_extensions"):
                    special = name
        if name == "reveal_type" and (special == "reveal_type" or sym is None) and len(e.args) == 1:
            t = self.expr(e.args[0])
            self.note(e, f'Revealed type is "{t}"')
            return t
        if special == "assert_type" and len(e.args) == 2:
            t = self.expr(e.args[0])
            want = self.prog.annotation(e.args[1], Scope(self.prog, self.mod))
            same = str(t) == str(want) or (subtype.is_equivalent(t, want) and not isinstance(t, AnyType)
                                           and not isinstance(want, AnyType) and type(t) is type(want))
            if not same:
                self.err(e, "assert-type", f"Expression is of type {q(t)}, not {q(want)}")
            return t
        if special == "cast" and len(e.args) == 2:
            self.expr(e.args[1])
            return self.prog.annotation(e.args[0], Scope(self.prog, self.mod))
        if special == "assert_never" and len(e.args) == 1:
            t = self.expr(e.args[0])
            if not isinstance(t, NeverType | AnyType):
                self.err(e, "arg-type", f'Argument 1 to "assert_never" has incompatible type {q(t)}; expected "Never"',
                         "some cases are not handled before this point")
            return NEVER
        if name == "super" and isinstance(f, ast.Name) and not e.args and self.cls is not None:
            mro = self.cls.mro()
            if len(mro) > 1 and self.cls.bases:
                return self.cls.bases[0]
            return ANY
        if name == "type" and isinstance(f, ast.Name) and sym is not None and sym.kind == "class" and len(e.args) == 1 \
                and not e.keywords:
            t = widen(self.expr(e.args[0]))
            return TypeType(t) if isinstance(t, Instance | TypeVarType) else named("type")
        if special in ("TypeVar", "dataclass", "overload", "final", "field"):
            return ANY
        return None

    # ------------------------------------------------------------ the dataflow driver

    def initial_state(self) -> State:
        st: State = {}
        if self.fn is None or self.sig is None:
            return st
        a = self.fn.args
        params = a.posonlyargs + a.args
        sig_params = list(self.sig.params)
        for p in sig_params:
            if p.name is None:
                continue
            t = p.type
            if p.kind.value == "star":
                t = TupleType((), t)
            elif p.kind.value == "star2":
                t = named("dict", named("str"), t)
            st[p.name] = t
            self.declared[p.name] = t
        for arg in params + a.kwonlyargs:
            st.setdefault(arg.arg, ANY)
            self.declared.setdefault(arg.arg, ANY)
        return st

    def run(self) -> Type:
        graph = cfgmod.build(self.body)
        self.declare_annotations()
        start = self.initial_state()
        ins: dict[int, State | None] = {b.id: None for b in graph.blocks}
        ins[graph.entry] = start
        visits: dict[int, int] = dict.fromkeys(ins, 0)
        order = graph.rpo()
        pos = {b: i for i, b in enumerate(order)}
        acyclic = all(pos[e.target] > pos[b.id] for b in graph.blocks if b.id in ins for e in b.succs)
        if acyclic:
            # In reverse postorder every predecessor of a block comes first, so one reporting pass suffices.
            return self.final_pass(graph, order, ins, single=True)
        work = [graph.entry]
        while work:
            work.sort(key=lambda b: pos[b])
            bid = work.pop(0)
            visits[bid] += 1
            st_in = ins[bid]
            st_out = self.run_block(graph.blocks[bid], st_in)
            for edge in graph.blocks[bid].succs:
                es = self.edge_state(st_in, st_out, edge)
                if es is None:
                    continue
                old = ins[edge.target]
                new = join_states(old, es)
                if visits[edge.target] > MAX_VISITS and new is not None:
                    new = {k: (self.declared.get(k, v)) for k, v in new.items()}
                if new != old:
                    ins[edge.target] = new
                    if edge.target not in work:
                        work.append(edge.target)
        return self.final_pass(graph, order, ins, single=False)

    def final_pass(self, graph: cfgmod.CFG, order: list[int], ins: dict[int, State | None], single: bool) -> Type:
        """Report and record with the converged states (or, for an acyclic graph, compute them on the way)."""
        self.reporting = True
        self.returns.clear()
        self.yields.clear()
        if self.recording:
            self.trace = FunctionTrace(self.fn.name if self.fn else "<module>", self.fn.lineno if self.fn else 1, graph)
        self.check_defaults(ins[graph.entry])
        for bid in order:
            st_in = ins[bid]
            if st_in is None:
                continue
            st_out = self.run_block(graph.blocks[bid], st_in)
            if self.trace is not None:
                self.trace.states[bid] = st_in
            for edge in graph.blocks[bid].succs:
                es = self.edge_state(st_in, st_out, edge)
                if self.trace is not None:
                    self.trace.edge_states[(bid, edge.target)] = es
                if single and es is not None:
                    ins[edge.target] = join_states(ins[edge.target], es)
        end_reachable = ins[graph.end] is not None
        return self.finish(end_reachable)

    def check_defaults(self, entry: State | None) -> None:
        """A default value must fit its parameter's annotation (no implicit Optional, as in mypy)."""
        if self.fn is None or self.sig is None or entry is None:
            return
        a = self.fn.args
        positional = a.posonlyargs + a.args
        pairs = list(zip(positional[len(positional) - len(a.defaults):], a.defaults, strict=True))
        pairs += [(arg, d) for arg, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is not None]
        types = {p.name: p.type for p in self.sig.params}
        self.state = dict(entry)
        for arg, default in pairs:
            want = types.get(arg.arg)
            if arg.annotation is None or want is None:
                continue
            self.check_against(default, want, "assignment", "Incompatible default for parameter "
                               f'"{arg.arg}" (default has type {{got}}, parameter has type {{want}})')

    def edge_state(self, st_in: State | None, st_out: State | None, edge: cfgmod.Edge) -> State | None:
        if edge.kind == "exception":
            return join_states(st_in, st_out)
        if edge.cond is not None:
            return self.narrowed(st_out, edge.cond, edge.positive)
        return st_out

    def run_block(self, block: cfgmod.Block, st: State | None) -> State | None:
        if st is None:
            return None
        self.state = dict(st)
        for kind, node in block.items:
            if self.state is None:
                break
            self.item(kind, node)
        return self.state

    def finish(self, end_reachable: bool) -> Type:
        if self.fn is None or self.sig is None:
            return ANY
        node = self.fn
        if self.is_generator:
            if self.ret_pending:
                return named("Generator", simplify_union([widen(y) for y in self.yields]) if self.yields else ANY,
                             named("NoneType"), named("NoneType"))
            return self.sig.ret
        if self.ret_pending:
            parts = [widen(r) for _, _, r in sorted(self.returns, key=lambda x: (x[0], x[1]))]
            if end_reachable:
                parts.append(named("NoneType"))
            return simplify_union(parts) if parts else NEVER
        ret = self.sig.ret
        if end_reachable and not isinstance(ret, AnyType) and not is_none(ret):
            if _trivial_body(node.body):
                if not self.ctx.abstract_ok(self.cls, node):
                    self.err(_def_head(node), "empty-body", "Missing return statement",
                             "the body is a placeholder; return a value or raise NotImplementedError")
            elif isinstance(ret, NeverType):
                self.err(_def_head(node), "misc", "Implicit return in function which does not return")
            else:
                self.err(_def_head(node), "return", "Missing return statement",
                         "add a final `return`, or include None in the return type")
        return ret

    def declare_annotations(self) -> None:
        tvars = {v.name: v for v in (self.sig.type_vars if self.sig else ())}
        if self.cls is not None:
            tvars.update({v.name: v for v in self.cls.type_vars})
        scope = Scope(self.prog, self.mod, tvars, self.cls)
        for n in self.annotated:
            if isinstance(n.target, ast.Name):
                if self.fn is None and n.target.id in self.mod.symbols and self.mod.symbols[n.target.id].declared:
                    self.declared[n.target.id] = self.mod.symbols[n.target.id].type
                    continue
                self.declared[n.target.id] = self.prog.annotation(n.annotation, scope) if self.fn is not None else \
                    self.ann_quiet(n.annotation, scope)

    def ann_quiet(self, e: ast.expr, scope: Scope) -> Type:
        before = len(self.prog.diags)
        t = self.prog.annotation(e, scope)
        del self.prog.diags[before:]
        return t

    # ------------------------------------------------------------ statements

    def item(self, kind: str, node: ast.AST) -> None:
        if kind == "test":
            assert isinstance(node, ast.expr)
            self.expr(node)
        elif kind == "for_iter":
            assert isinstance(node, ast.For | ast.AsyncFor)
            t = self.expr(node.iter)
            self.ctx.for_elems[id(node)] = self.iter_elem(t, node.iter)
        elif kind == "for_next":
            assert isinstance(node, ast.For | ast.AsyncFor)
            self.bind_target(node.target, self.ctx.for_elems.get(id(node), ANY), node.iter)
        elif kind == "with":
            assert isinstance(node, ast.withitem)
            t = self.expr(node.context_expr)
            if node.optional_vars is not None:
                enter = member_type(t, "__enter__")
                v = enter[0].ret if enter is not None and isinstance(enter[0], CallableType) else ANY
                self.bind_target(node.optional_vars, v, node.context_expr)
        elif kind == "except":
            assert isinstance(node, ast.ExceptHandler)
            exc: Type = ANY
            if node.type is not None:
                classes = self._class_list(self.expr(node.type))
                exc = make_union(classes) if classes else ANY
            if node.name:
                assert self.state is not None
                self.state[node.name] = exc
                self.declared.setdefault(node.name, exc)
        elif kind == "case":
            assert isinstance(node, ast.match_case)
            for n in ast.walk(node.pattern):
                if isinstance(n, ast.MatchAs | ast.MatchStar) and n.name and self.state is not None:
                    self.state[n.name] = ANY
            if node.guard is not None:
                self.expr(node.guard)
        else:
            assert isinstance(node, ast.stmt)
            self.stmt(node)

    def stmt(self, s: ast.stmt) -> None:
        if isinstance(s, ast.Expr):
            t = self.expr(s.value)
            if isinstance(t, NeverType) and isinstance(s.value, ast.Call):
                self.state = None
        elif isinstance(s, ast.Assign):
            if len(s.targets) == 1:
                self.assign(s.targets[0], s.value)
            else:
                t = self.expr(s.value)
                for tgt in s.targets:
                    self.bind_target(tgt, t, s.value)
        elif isinstance(s, ast.AnnAssign):
            if isinstance(s.target, ast.Name):
                want = self.declared.get(s.target.id, ANY)
                if self.fn is None and s.target.id in self.mod.symbols:
                    want = self.mod.symbols[s.target.id].type
                    self.declared[s.target.id] = want
                if s.value is not None:
                    t = self.check_against(s.value, want, "assignment",
                                           "Incompatible types in assignment (expression has type {got}, variable has type {want})")
                    assert self.state is not None
                    self.state[s.target.id] = self.narrow_on_assign(want, t)
                    self.record(s.target, self.state[s.target.id])
            elif s.value is not None:
                self.assign(s.target, s.value)
        elif isinstance(s, ast.AugAssign):
            cur = self.expr(s.target) if not isinstance(s.target, ast.Subscript) else self.expr(
                ast.copy_location(ast.Subscript(s.target.value, s.target.slice, ast.Load()), s.target))
            rhs = self.expr(s.value)
            res = self.binop_types(cur, type(s.op), rhs, s, inplace=True)
            self.bind_target(s.target, res, s)
        elif isinstance(s, ast.Return):
            self.check_return(s)
        elif isinstance(s, ast.Raise):
            exc = named("BaseException")
            for part in (s.exc, s.cause):
                if part is None:
                    continue
                t = self.expr(part)
                if not all(isinstance(i, AnyType) or is_subtype(i, exc) or is_subtype(i, TypeType(exc))
                           or (part is s.cause and is_none(i)) for i in items_of(t)):
                    self.err(part, "misc", "Exception must be derived from BaseException")
        elif isinstance(s, ast.Delete):
            for target in s.targets:
                if isinstance(target, ast.Name) and target.id in self.locals and self.state is not None:
                    self.name_type(target)
                    self.state[target.id] = DELETED
                elif isinstance(target, ast.Subscript):
                    base = self.expr(target.value)
                    key = self.expr(target.slice)
                    m = member_type(base, "__delitem__") if not isinstance(base, AnyType | TypedDictType) else None
                    if m is not None:
                        from .expr import Arg
                        self.call_type(m[0], [Arg(None, key)], target, None)
                    elif isinstance(base, TypedDictType):  # every key is required (only total TypedDicts exist)
                        self.err(target, "misc", f'Key "{key.value!s}" of TypedDict "{base.name}" cannot be deleted'
                                 if isinstance(key, LiteralType) else f'TypedDict "{base.name}" items cannot be deleted')
                    elif not isinstance(base, AnyType):
                        self.err(target, "attr-defined", f'{q(base)} has no attribute "__delitem__"')
        elif isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef):
            for d in s.decorator_list:
                self.expr(d) if not isinstance(d, ast.Name) or d.id not in ("overload", "staticmethod", "classmethod", "property") else None
            if self.fn is not None and isinstance(s, FuncDef):
                sig = self.ctx.nested_signature(s, self)
                assert self.state is not None
                self.state[s.name] = sig
                self.declared[s.name] = sig
            elif self.fn is None and self.state is not None:
                sym = self.mod.symbols.get(s.name)
                if sym is not None:
                    self.state[s.name] = self.symbol_type(sym)
        elif isinstance(s, ast.ClassDef):
            if self.fn is None:
                self.ctx.check_class_body(self.mod, s, self)
                sym = self.mod.symbols.get(s.name)
                if sym is not None and self.state is not None:
                    self.state[s.name] = sym.type
            elif self.state is not None:
                self.state[s.name] = ANY
        elif isinstance(s, ast.Import | ast.ImportFrom):
            if self.fn is not None and self.state is not None:
                for a in s.names:
                    self.state[a.asname or a.name.split(".")[0]] = ANY
            elif self.state is not None:
                for a in s.names:
                    local = a.asname or a.name.split(".")[0]
                    sym = self.mod.symbols.get(local)
                    if sym is not None:
                        self.state[local] = self.symbol_type(sym)

    def check_return(self, s: ast.Return) -> None:
        if self.sig is None:
            if s.value is not None:
                self.expr(s.value)
            return
        if self.ret_pending or self.is_generator:
            t = self.expr(s.value) if s.value is not None else named("NoneType")
            self.returns.append((s.lineno, s.col_offset, t))
            return
        want = self.sig.ret
        if s.value is None:
            if not is_subtype(named("NoneType"), want) and not isinstance(want, NeverType):
                self.err(s, "return-value", "Return value expected")
            return
        if isinstance(want, NeverType):
            self.expr(s.value)
            self.err(s, "misc", "Return statement in function which does not return")
            return
        self.check_against(s.value, want, "return-value", "Incompatible return value type (got {got}, expected {want})")

    def narrow_on_assign(self, declared: Type, assigned: Type) -> Type:
        if isinstance(declared, AnyType):
            return declared
        if isinstance(declared, UnionType) and is_subtype(assigned, declared):
            if any(isinstance(i, LiteralType) for i in items_of(declared)):
                return assigned
            return widen(assigned) if is_subtype(widen(assigned), declared) else assigned
        return declared

    def assign(self, target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, ast.Name) and target.id in self.nonlocals and self.fn is not None:
            outer = self.lookup_outer(target.id)
            if outer is not None and not isinstance(outer, AnyType):
                self.check_against(value, outer, "assignment",
                                   "Incompatible types in assignment (expression has type {got}, variable has type {want})")
                return
        if isinstance(target, ast.Name):
            want = self.declared.get(target.id)
            if want is None and self.fn is None:
                sym = self.mod.symbols.get(target.id)
                if sym is not None and sym.declared and sym.kind == "var":
                    want = sym.type
            if want is not None and target.id not in self.partial_none:
                t = self.check_against(value, want, "assignment",
                                       "Incompatible types in assignment (expression has type {got}, variable has type {want})")
                assert self.state is not None
                self.state[target.id] = self.narrow_on_assign(want, t)
                self.record(target, self.state[target.id])
                return
            t = self.expr(value)
            self.assign_name(target, t, value)
            return
        if isinstance(target, ast.Attribute):
            obj = self.expr(target.value)
            self.check_writable(obj, target)
            want = self.attr_declared(obj, target.attr, value)
            if want is None:
                return
            self.check_against(value, want, "assignment",
                               "Incompatible types in assignment (expression has type {got}, variable has type {want})")
            return
        if isinstance(target, ast.Subscript):
            self.store_subscript(target, self.expr(value, self.subscript_expected(target)), value)
            return
        t = self.expr(value)
        self.bind_target(target, t, value)

    def subscript_expected(self, target: ast.Subscript) -> Type | None:
        self.quiet += 1
        try:
            base = self.expr(target.value)
            if isinstance(base, TypedDictType) and isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
                return base.get(target.slice.value)
            m = member_type(base, "__setitem__")
            if m is not None and isinstance(m[0], CallableType) and len(m[0].params) == 2:
                return m[0].params[1].type
        finally:
            self.quiet -= 1
        return None

    def store_subscript(self, target: ast.Subscript, vt: Type, node: ast.AST) -> None:
        base = self.expr(target.value)
        if isinstance(base, TypedDictType):
            it = self.expr(target.slice)
            if isinstance(it, LiteralType) and isinstance(it.value, str):
                want = base.get(it.value)
                if want is None:
                    self.err(target.slice, "typeddict-unknown-key", f'TypedDict "{base.name}" has no key "{it.value}"')
                elif not is_subtype(vt, want):
                    self.err(node, "typeddict-item", f'Value of "{it.value}" has incompatible type {q(vt)}; expected {q(want)}')
            return
        if isinstance(base, AnyType):
            self.expr(target.slice)
            return
        m = member_type(base, "__setitem__")
        it = self.expr(target.slice)
        if m is None:
            self.err(target, "index", f"Unsupported target for indexed assignment ({q(base)})")
            return
        from .expr import Arg
        self.call_type(m[0], [Arg(None, it), Arg(None, vt)], node, None)

    def check_writable(self, obj: Type, target: ast.Attribute) -> None:
        """Assigning to a property that has no setter fails at run time."""
        for item in items_of(obj):
            inst = subtype.as_instance(item) if not isinstance(item, TypeType) else None
            found = inst.info.lookup(target.attr) if inst is not None else None
            if found is not None and not found[1].settable:
                self.err(target, "misc", f'Property "{target.attr}" defined in "{found[0].name}" is read-only')
                return

    def attr_declared(self, obj: Type, attr: str, value: ast.expr) -> Type | None:
        inst = obj if isinstance(obj, Instance) else obj.upper_bound if isinstance(obj, TypeVarType) and \
            isinstance(obj.upper_bound, Instance) else None
        if inst is not None:
            found = inst.info.lookup(attr)
            if found is not None and found[1].pending and self.fn is not None and found[1].node is self.fn:
                t = widen(self.expr(value))
                found[1].type = t
                found[1].pending = False
                return None
            if found is not None and found[1].pending:
                self.ctx.ensure_member(found[0], found[1])
        if isinstance(obj, AnyType):
            self.expr(value)
            return None
        t = self.attribute(obj, attr, value)
        if isinstance(t, AnyType):
            self.expr(value)
            return None
        return t

    def assign_name(self, target: ast.Name, t: Type, value: ast.AST | None) -> None:
        name = target.id
        assert self.state is not None
        if name in self.nonlocals and self.fn is not None:  # global or nonlocal: the outer declaration decides
            outer = self.lookup_outer(name)
            if outer is not None and not isinstance(outer, AnyType) and not is_subtype(t, outer):
                self.err(value or target, "assignment",
                         f"Incompatible types in assignment (expression has type {q(t)}, variable has type {q(outer)})")
            if outer is not None:
                return
        if self.fresh_binding:
            self.state[name] = widen(t)
            self.record(target, self.state[name])
            return
        if name in self.partial_none and not is_none(t):
            self.declared[name] = make_union([widen(t), named("NoneType")])
            self.partial_none.discard(name)
        want = self.declared.get(name)
        if want is None:
            if self.fn is None and name in self.mod.symbols and self.mod.symbols[name].kind in ("class", "func", "module"):
                want = None
            else:
                self.declared[name] = widen(t)
                if is_none(t):
                    self.partial_none.add(name)
                want = self.declared[name]
        if want is not None and not is_subtype(t, want):
            self.err(value or target, "assignment",
                     f"Incompatible types in assignment (expression has type {q(t)}, variable has type {q(want)})",
                     self.hint(t, want))
            self.state[name] = want
        else:
            self.state[name] = widen(t) if want is None else self.narrow_on_assign_inferred(want, t)
        self.record(target, self.state[name])

    def narrow_on_assign_inferred(self, declared: Type, t: Type) -> Type:
        if isinstance(declared, UnionType):
            return widen(t) if is_subtype(widen(t), declared) else t
        return declared

    def bind_target(self, target: ast.expr, t: Type, value: ast.AST | None = None) -> None:
        if isinstance(target, ast.Name):
            self.assign_name(target, t, value)
        elif isinstance(target, ast.Tuple | ast.List):
            elts = target.elts
            star = next((i for i, x in enumerate(elts) if isinstance(x, ast.Starred)), None)
            if isinstance(t, TupleType) and t.variadic is None and star is None:
                if len(t.items) != len(elts):
                    self.err(target, "misc", f"{'Too many' if len(t.items) > len(elts) else 'Need more'} values to unpack "
                             f"({len(elts)} expected, {len(t.items)} given)")
                    for x in elts:
                        self.bind_target(x, ANY, value)
                    return
                for x, it in zip(elts, t.items, strict=True):
                    self.bind_target(x, it, value)
                return
            elem = self.iter_elem(t, value or target)
            for x in elts:
                if isinstance(x, ast.Starred):
                    self.bind_target(x.value, named("list", widen(elem)), value)
                else:
                    self.bind_target(x, elem, value)
        elif isinstance(target, ast.Attribute):
            obj = self.expr(target.value)
            self.check_writable(obj, target)
            want = self.attribute(obj, target.attr, target)
            if not is_subtype(t, want):
                self.err(target, "assignment", f"Incompatible types in assignment (expression has type {q(t)}, "
                         f"variable has type {q(want)})")
        elif isinstance(target, ast.Subscript):
            self.store_subscript(target, t, target)
        elif isinstance(target, ast.Starred):
            self.bind_target(target.value, t, value)


def _self_param(sig: CallableType, fn: FuncDef | None, me: Instance, self_tv: TypeVarType) -> CallableType:
    """Give an unannotated ``self`` (or ``cls``) the Self type variable instead of the class."""
    if fn is None or not sig.params or not fn.args.args or fn.args.args[0].annotation is not None:
        return sig
    first = sig.params[0]
    if first.type == me:
        t: Type = self_tv
    elif first.type == TypeType(me):
        t = TypeType(self_tv)
    else:
        return sig
    params = (Param(first.name, t, first.kind, first.positional_only),) + sig.params[1:]
    return CallableType(params, sig.ret, sig.type_vars, sig.name, sig.any_params, sig.is_type_obj)


def _def_head(fn: FuncDef) -> ast.AST:
    head = ast.Name(fn.name)
    head.lineno, head.col_offset = fn.lineno, fn.col_offset
    head.end_lineno, head.end_col_offset = fn.lineno, fn.col_offset + 4 + len(fn.name)
    return head


