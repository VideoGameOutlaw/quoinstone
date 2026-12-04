"""List, set, tuple and dict displays, comprehensions and lambdas, checked against an expected type."""

from __future__ import annotations

import ast

from . import subtype
from .base import CheckerBase
from .subtype import is_subtype, named, promote_join, simplify_union
from .types import (
    ANY,
    AnyType,
    CallableType,
    Instance,
    Kind,
    Param,
    TupleType,
    Type,
    TypedDictType,
    has_literal,
    items_of,
    type_var_ids,
    widen,
)


def q(t: Type) -> str:
    return f'"{t}"'


def seq_context(expected: Type | None, container: str) -> Type | None:
    """Element type that a list or set display should aim for, read from the expected type.

    Every collection base of ``list`` and ``set`` (``Sequence``, ``Iterable``, ``AbstractSet``...)
    takes the element type as its first argument, so that argument is the context.
    """
    if expected is None:
        return None
    for item in items_of(expected):
        if isinstance(item, AnyType):
            return ANY
        if isinstance(item, Instance) and item.args and subtype.BUILTINS[container].has_base(item.info):
            return item.args[0]
    return None


class DisplayChecker(CheckerBase):
    def seq_display(self, e: ast.expr, elts: list[ast.expr], kind: str, expected: Type | None) -> Type:
        ctx = seq_context(expected, kind)
        types: list[Type] = []
        for n, x in enumerate(elts):
            if isinstance(x, ast.Starred):
                types.append(self.iter_elem(self.expr(x.value), x.value))
                continue
            t = self.expr(x, ctx)
            if ctx is not None and not is_subtype(t, ctx):
                self.err(x, f"{kind}-item" if kind == "list" else "arg-type",
                         f"{kind.capitalize()} item {n} has incompatible type {q(widen(t))}; expected {q(ctx)}")
            types.append(t)
        if ctx is not None:
            return named(kind, ctx)
        if not types:
            return named(kind, ANY)
        return named(kind, promote_join([widen(t) for t in types]))

    def tuple_display(self, e: ast.Tuple, expected: Type | None) -> Type:
        ctxs: list[Type | None] = [None] * len(e.elts)
        for item in items_of(expected) if expected is not None else ():
            if isinstance(item, TupleType):
                if item.variadic is not None:
                    ctxs = [item.variadic] * len(e.elts)
                elif len(item.items) == len(e.elts):
                    ctxs = list(item.items)
                break
        if any(isinstance(x, ast.Starred) for x in e.elts):
            elems = [self.iter_elem(self.expr(x.value), x.value) if isinstance(x, ast.Starred) else self.expr(x)
                     for x in e.elts]
            return TupleType((), widen(simplify_union(elems)))
        return TupleType(tuple(self.expr(x, c) for x, c in zip(e.elts, ctxs, strict=True)))

    def dict_display(self, e: ast.Dict, expected: Type | None) -> Type:
        td = next((i for i in items_of(expected) if isinstance(i, TypedDictType)), None) if expected else None
        if td is not None:
            seen: set[str] = set()
            for k, v in zip(e.keys, e.values, strict=True):
                if k is None or not (isinstance(k, ast.Constant) and isinstance(k.value, str)):
                    self.err(k or v, "typeddict-item", f'Expected TypedDict key to be a string literal for "{td.name}"')
                    self.expr(v)
                    continue
                want = td.get(k.value)
                seen.add(k.value)
                if want is None:
                    self.err(k, "typeddict-unknown-key", f'Extra key "{k.value}" for TypedDict "{td.name}"')
                    self.expr(v)
                    continue
                got = self.expr(v, want)
                if not is_subtype(got, want):
                    got = got if has_literal(want) else widen(got)
                    self.err(v, "typeddict-item", f'Incompatible types (expression has type {q(got)}, '
                             f'TypedDict item "{k.value}" has type {q(want)})')
            missing = [k for k, _ in td.items if k not in seen]
            if missing:
                self.err(e, "typeddict-item", f'Missing key{"s" if len(missing) > 1 else ""} '
                         + ", ".join(f'"{m}"' for m in missing) + f' for TypedDict "{td.name}"')
            return td
        kctx: Type | None = None
        vctx: Type | None = None
        for item in items_of(expected) if expected is not None else ():
            if isinstance(item, AnyType):
                kctx = vctx = ANY
            elif isinstance(item, Instance) and len(item.args) == 2 and subtype.BUILTINS["dict"].has_base(item.info):
                kctx, vctx = item.args
                break
        keys: list[Type] = []
        vals: list[Type] = []
        for n, (k, v) in enumerate(zip(e.keys, e.values, strict=True)):
            if k is None:
                self.expr(v)
                continue
            kt = self.expr(k, kctx)
            vt = self.expr(v, vctx)
            if kctx is not None and vctx is not None and not (is_subtype(kt, kctx) and is_subtype(vt, vctx)):
                self.err(k, "dict-item", f'Dict entry {n} has incompatible type {q(kt)}: {q(vt)}; expected {q(kctx)}: {q(vctx)}')
            keys.append(kt)
            vals.append(vt)
        if kctx is not None and vctx is not None:
            return named("dict", kctx, vctx)
        if not keys:
            return named("dict", ANY, ANY)
        return named("dict", promote_join([widen(k) for k in keys]), promote_join([widen(v) for v in vals]))

    def comprehension(self, e: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp,
                      expected: Type | None) -> Type:
        saved = self.state
        saved_locals = self.locals
        saved_declared = dict(self.declared)
        self.state = dict(saved or {})  # None in a branch that narrowing ruled out (checked quietly)
        try:
            for gen in e.generators:
                elem = self.iter_elem(self.expr(gen.iter), gen.iter)
                self.locals = self.locals | {n.id for n in ast.walk(gen.target) if isinstance(n, ast.Name)}
                self.fresh_binding = True
                try:
                    self.bind_target(gen.target, elem)
                finally:
                    self.fresh_binding = False
                for cond in gen.ifs:
                    self.expr(cond)
                    narrowed = self.narrowed(self.state, cond, True)
                    if narrowed is not None:
                        self.state = narrowed
            if isinstance(e, ast.DictComp):
                k = widen(self.expr(e.key))
                v = widen(self.expr(e.value))
                return named("dict", k, v)
            kind = {ast.ListComp: "list", ast.SetComp: "set", ast.GeneratorExp: "Iterable"}[type(e)]
            ctx = seq_context(expected, "list" if kind == "Iterable" else kind)
            t = self.expr(e.elt, ctx)
            if ctx is not None and is_subtype(t, ctx):
                t = ctx
            t = widen(t)
            if kind == "Iterable":
                return named("Generator", t, named("NoneType"), named("NoneType"))
            return named(kind, t)
        finally:
            self.state = saved
            self.locals = saved_locals
            self.declared = saved_declared

    def lambda_(self, e: ast.Lambda, expected: Type | None) -> Type:
        ctx = next((i for i in items_of(expected) if isinstance(i, CallableType)), None) if expected else None
        names = [a.arg for a in e.args.posonlyargs + e.args.args]
        ptypes: list[Type] = []
        for i in range(len(names)):
            if ctx is not None and not ctx.any_params and i < len(ctx.params):
                ptypes.append(ctx.params[i].type)
            else:
                ptypes.append(ANY)
        saved = self.state
        inner = {k: self.declared.get(k, v) for k, v in (saved or {}).items()}
        inner.update(zip(names, ptypes, strict=True))
        self.state = inner
        saved_locals = set(self.locals)
        self.locals |= set(names)
        try:
            ret_ctx = ctx.ret if ctx is not None and not type_var_ids(ctx.ret) else None
            body = self.expr(e.body, ret_ctx)
        finally:
            self.state = saved
            self.locals = saved_locals
        defaults = [None] * (len(names) - len(e.args.defaults)) + list(e.args.defaults)
        params = tuple(Param(n, t, Kind.OPT if d is not None else Kind.POS) for n, t, d in zip(names, ptypes, defaults, strict=True))
        if ret_ctx is not None and is_subtype(body, ret_ctx) and not isinstance(ret_ctx, AnyType):
            body = ret_ctx
        return CallableType(params, widen(body) if ret_ctx is None or not has_literal(ret_ctx) else body, name="lambda")
