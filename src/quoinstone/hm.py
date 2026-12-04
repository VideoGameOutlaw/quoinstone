"""Optional Hindley-Milner inference for fully unannotated functions (``--hm``).

Algorithm W with let-polymorphism over a small pure fragment: names, int/float/str/bool/None
constants, arithmetic and comparison operators, ``not``, conditional expressions, calls,
lambdas, tuples, homogeneous lists, list indexing, ``return``, ``if`` and single-name
assignments. Operators are typed as ``a -> a -> a`` with a constraint set on ``a`` (``+`` allows
int, float and str), so a function that stays polymorphic generalises to a *constrained*
TypeVar, the same thing PEP 484 writes as ``TypeVar("T", int, float, str)``. There is no
numeric promotion inside the fragment: ``1 + 2.5`` does not unify. A function outside the
fragment, or one that fails to unify, keeps the default treatment (parameters are ``Any``).
"""

from __future__ import annotations

import ast
import itertools
from dataclasses import dataclass

from .semanal import Module, Program
from .subtype import named
from .types import ANY, CallableType, Kind, Param, TupleType, Type, TypeVarType, fresh_id

NUMERIC = frozenset({"int", "float"})
ADDABLE = frozenset({"int", "float", "str"})
ORDER = ("int", "float", "str")


class Unsupported(Exception):
    pass


@dataclass(frozen=True)
class TV:
    id: int


@dataclass(frozen=True)
class TC:
    name: str  # int, float, str, bool, None, list, tuple, fun
    args: tuple[object, ...] = ()


@dataclass(frozen=True)
class Scheme:
    vars: frozenset[int]
    type: object


class Solver:
    def __init__(self) -> None:
        self.sub: dict[int, object] = {}
        self.allowed: dict[int, frozenset[str]] = {}
        self.ids = itertools.count(1)

    def fresh(self, allowed: frozenset[str] | None = None) -> TV:
        v = TV(next(self.ids))
        if allowed is not None:
            self.allowed[v.id] = allowed
        return v

    def find(self, t: object) -> object:
        while isinstance(t, TV) and t.id in self.sub:
            t = self.sub[t.id]
        return t

    def resolve(self, t: object) -> object:
        t = self.find(t)
        if isinstance(t, TC):
            return TC(t.name, tuple(self.resolve(a) for a in t.args))
        return t

    def occurs(self, v: TV, t: object) -> bool:
        t = self.find(t)
        if isinstance(t, TV):
            return t.id == v.id
        return isinstance(t, TC) and any(self.occurs(v, a) for a in t.args)

    def unify(self, a: object, b: object) -> None:
        a, b = self.find(a), self.find(b)
        if isinstance(a, TV) and isinstance(b, TV):
            if a.id == b.id:
                return
            if a.id in self.allowed or b.id in self.allowed:
                both = self.allowed.get(a.id, ADDABLE | {"bool", "None", "list", "tuple", "fun"}) & \
                    self.allowed.get(b.id, ADDABLE | {"bool", "None", "list", "tuple", "fun"})
                if not both:
                    raise Unsupported("constraint sets do not intersect")
                self.allowed[b.id] = frozenset(both)
            self.sub[a.id] = b
            return
        if isinstance(b, TV):
            a, b = b, a
        if isinstance(a, TV):
            assert isinstance(b, TC)
            if self.occurs(a, b):
                raise Unsupported("infinite type")
            if a.id in self.allowed and b.name not in self.allowed[a.id]:
                raise Unsupported(f"{b.name} not allowed here")
            self.sub[a.id] = b
            return
        assert isinstance(a, TC) and isinstance(b, TC)
        if a.name != b.name or len(a.args) != len(b.args):
            raise Unsupported(f"cannot unify {a.name} with {b.name}")
        for x, y in zip(a.args, b.args, strict=True):
            self.unify(x, y)

    def free(self, t: object) -> set[int]:
        t = self.find(t)
        if isinstance(t, TV):
            return {t.id}
        if isinstance(t, TC):
            out: set[int] = set()
            for a in t.args:
                out |= self.free(a)
            return out
        return set()

    def instantiate(self, s: Scheme) -> object:
        env: dict[int, TV] = {}
        for v in s.vars:
            env[v] = self.fresh(self.allowed.get(v))
        return self._copy(s.type, env)

    def _copy(self, t: object, env: dict[int, TV]) -> object:
        t = self.find(t)
        if isinstance(t, TV):
            return env.get(t.id, t)
        if isinstance(t, TC):
            return TC(t.name, tuple(self._copy(a, env) for a in t.args))
        return t

    def generalize(self, t: object, env: dict[str, Scheme]) -> Scheme:
        bound: set[int] = set()
        for s in env.values():
            bound |= self.free(s.type) - set(s.vars)
        return Scheme(frozenset(self.free(t) - bound), t)


def to_hm(t: Type) -> object:
    from .types import Instance, is_none
    if is_none(t):
        return TC("None")
    if isinstance(t, Instance) and t.info.module == "builtins":
        if t.info.name in ("int", "float", "str", "bool") and not t.args:
            return TC(t.info.name)
        if t.info.name == "list" and len(t.args) == 1:
            return TC("list", (to_hm(t.args[0]),))
    if isinstance(t, TupleType) and t.variadic is None:
        return TC("tuple", tuple(to_hm(i) for i in t.items))
    raise Unsupported(f"type {t} is outside the fragment")


class Inferer:
    def __init__(self, prog: Program, mod: Module) -> None:
        self.prog = prog
        self.mod = mod
        self.s = Solver()
        self.top: dict[str, Scheme] = {}

    def builtin(self, name: str) -> object:
        s = self.s
        if name == "len":
            a = s.fresh()
            return TC("fun", (TC("list", (a,)), TC("int")))
        if name == "str":
            return TC("fun", (s.fresh(), TC("str")))
        if name == "abs":
            a = s.fresh(NUMERIC)
            return TC("fun", (a, a))
        if name in ("int", "float") :
            return TC("fun", (s.fresh(NUMERIC | {"str", "bool"}), TC(name)))
        if name == "print":
            return TC("fun", (s.fresh(), TC("None")))
        sym = self.mod.symbols.get(name) or self.prog.builtins.symbols.get(name)
        if sym is not None and sym.kind == "func" and isinstance(sym.type, CallableType) and not sym.pending \
                and not sym.hm:
            c = sym.type
            if c.type_vars or any(p.kind is not Kind.POS for p in c.params):
                raise Unsupported("generic or non-positional signature")
            return TC("fun", tuple(to_hm(p.type) for p in c.params) + (to_hm(c.ret),))
        raise Unsupported(f"name {name} is outside the fragment")

    def expr(self, e: ast.expr, env: dict[str, Scheme]) -> object:
        s = self.s
        if isinstance(e, ast.Constant):
            value = e.value
            for py, nm in ((bool, "bool"), (int, "int"), (float, "float"), (str, "str")):
                if type(value) is py:
                    return TC(nm)
            if value is None:
                return TC("None")
            raise Unsupported("constant")
        if isinstance(e, ast.Name):
            if e.id in env:
                return s.instantiate(env[e.id])
            if e.id in self.top:
                return s.instantiate(self.top[e.id])
            return self.builtin(e.id)
        if isinstance(e, ast.BinOp):
            op = type(e.op)
            allowed = ADDABLE if op is ast.Add else NUMERIC
            if op not in (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod):
                raise Unsupported("operator")
            a = s.fresh(allowed)
            s.unify(a, self.expr(e.left, env))
            s.unify(a, self.expr(e.right, env))
            return TC("float") if op is ast.Div else a
        if isinstance(e, ast.UnaryOp):
            t = self.expr(e.operand, env)
            if isinstance(e.op, ast.Not):
                return TC("bool")
            if isinstance(e.op, ast.USub | ast.UAdd):
                a = s.fresh(NUMERIC)
                s.unify(a, t)
                return a
            raise Unsupported("unary operator")
        if isinstance(e, ast.Compare):
            if len(e.ops) != 1:
                raise Unsupported("chained comparison")
            cmp = e.ops[0]
            left, right = self.expr(e.left, env), self.expr(e.comparators[0], env)
            if isinstance(cmp, ast.Eq | ast.NotEq):
                s.unify(left, right)
            elif isinstance(cmp, ast.Lt | ast.LtE | ast.Gt | ast.GtE):
                a = s.fresh(ADDABLE)
                s.unify(a, left)
                s.unify(a, right)
            else:
                raise Unsupported("comparison")
            return TC("bool")
        if isinstance(e, ast.BoolOp):
            r = self.expr(e.values[0], env)
            for part in e.values[1:]:
                s.unify(r, self.expr(part, env))
            return r
        if isinstance(e, ast.IfExp):
            self.expr(e.test, env)
            r = self.expr(e.body, env)
            s.unify(r, self.expr(e.orelse, env))
            return r
        if isinstance(e, ast.Call):
            if e.keywords or any(isinstance(a, ast.Starred) for a in e.args):
                raise Unsupported("call form")
            f = self.expr(e.func, env)
            ret = s.fresh()
            s.unify(f, TC("fun", tuple(self.expr(a, env) for a in e.args) + (ret,)))
            return ret
        if isinstance(e, ast.Lambda):
            largs = e.args
            if largs.posonlyargs or largs.vararg or largs.kwonlyargs or largs.kwarg or largs.defaults:
                raise Unsupported("lambda form")
            inner = dict(env)
            ps: list[object] = []
            for arg in largs.args:
                pv = s.fresh()
                ps.append(pv)
                inner[arg.arg] = Scheme(frozenset(), pv)
            return TC("fun", tuple(ps) + (self.expr(e.body, inner),))
        if isinstance(e, ast.Tuple):
            return TC("tuple", tuple(self.expr(x, env) for x in e.elts))
        if isinstance(e, ast.List):
            el = s.fresh()
            for x in e.elts:
                s.unify(el, self.expr(x, env))
            return TC("list", (el,))
        if isinstance(e, ast.Subscript) and not isinstance(e.slice, ast.Slice):
            el = s.fresh()
            s.unify(self.expr(e.value, env), TC("list", (el,)))
            s.unify(self.expr(e.slice, env), TC("int"))
            return el
        raise Unsupported(type(e).__name__)

    def stmts(self, body: list[ast.stmt], env: dict[str, Scheme], ret: object) -> None:
        for st in body:
            if isinstance(st, ast.Return):
                self.s.unify(ret, self.expr(st.value, env) if st.value is not None else TC("None"))
            elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                name = st.targets[0].id
                t = self.expr(st.value, env)
                if name in env:
                    self.s.unify(self.s.instantiate(env[name]), t)
                else:
                    env[name] = self.s.generalize(t, env)
            elif isinstance(st, ast.If):
                self.expr(st.test, env)
                self.stmts(st.body, env, ret)
                self.stmts(st.orelse, env, ret)
            elif isinstance(st, ast.Expr):
                if not (isinstance(st.value, ast.Constant) and isinstance(st.value.value, str)):
                    self.expr(st.value, env)
            elif isinstance(st, ast.Pass):
                continue
            else:
                raise Unsupported(type(st).__name__)

    def function(self, fn: ast.FunctionDef) -> Scheme:
        a = fn.args
        if a.posonlyargs or a.vararg or a.kwonlyargs or a.kwarg or a.defaults or fn.decorator_list or fn.type_params:
            raise Unsupported("signature form")
        s = self.s
        env: dict[str, Scheme] = {}
        params = []
        for arg in a.args:
            v = s.fresh()
            params.append(v)
            env[arg.arg] = Scheme(frozenset(), v)
        ret = s.fresh()
        ftype = TC("fun", tuple(params) + (ret,))
        env[fn.name] = Scheme(frozenset(), ftype)  # recursion is monomorphic
        self.stmts(fn.body, env, ret)
        if not _always_returns(fn.body):
            s.unify(ret, TC("None"))
        return Scheme(frozenset(s.free(ftype)), s.resolve(ftype))


def _always_returns(body: list[ast.stmt]) -> bool:
    if not body:
        return False
    last = body[-1]
    if isinstance(last, ast.Return):
        return True
    if isinstance(last, ast.If):
        return _always_returns(last.body) and _always_returns(last.orelse)
    return any(isinstance(s, ast.Return) for s in body) and _always_returns(body[:-1])


def _unannotated(fn: ast.FunctionDef) -> bool:
    a = fn.args
    return fn.returns is None and all(x.annotation is None for x in a.posonlyargs + a.args + a.kwonlyargs)


def from_hm(t: object, s: Solver, tvars: dict[int, TypeVarType]) -> Type:
    t = s.find(t)
    if isinstance(t, TV):
        if t.id not in tvars:
            allowed = s.allowed.get(t.id)
            values = tuple(named(n) for n in ORDER if allowed is not None and n in allowed)
            tvars[t.id] = TypeVarType(f"T{len(tvars) + 1}", fresh_id(), named("object"), values)
        return tvars[t.id]
    assert isinstance(t, TC)
    if t.name == "None":
        return named("NoneType")
    if t.name in ("int", "float", "str", "bool"):
        return named(t.name)
    if t.name == "list":
        return named("list", from_hm(t.args[0], s, tvars))
    if t.name == "tuple":
        return TupleType(tuple(from_hm(a, s, tvars) for a in t.args))
    if t.name == "fun":
        return CallableType(tuple(Param(None, from_hm(a, s, tvars), Kind.POS, True) for a in t.args[:-1]),
                            from_hm(t.args[-1], s, tvars))
    return ANY


def infer_module(prog: Program, mod: Module) -> dict[str, CallableType]:
    """Give every fully unannotated top-level function in the fragment a polymorphic signature."""
    if mod.tree is None:
        return {}
    inf = Inferer(prog, mod)
    out: dict[str, CallableType] = {}
    for stmt in mod.tree.body:
        if not isinstance(stmt, ast.FunctionDef) or not _unannotated(stmt):
            continue
        sym = mod.symbols.get(stmt.name)
        if sym is None or sym.node is not stmt:
            continue
        saved = (dict(inf.s.sub), dict(inf.s.allowed))
        try:
            scheme = inf.function(stmt)
        except Unsupported:
            inf.s.sub, inf.s.allowed = saved
            continue
        inf.top[stmt.name] = scheme
        tvars: dict[int, TypeVarType] = {}
        ft = scheme.type
        assert isinstance(ft, TC)
        params = tuple(Param(a.arg, from_hm(t, inf.s, tvars), Kind.POS) for a, t in zip(stmt.args.args, ft.args[:-1], strict=True))
        ret = from_hm(ft.args[-1], inf.s, tvars)
        sig = CallableType(params, ret, tuple(tvars.values()), stmt.name)
        sym.type, sym.pending = sig, False
        sym.hm = True
        out[stmt.name] = sig
    return out
