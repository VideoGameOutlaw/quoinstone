"""Expression checking with an expected type flowing inward (bidirectional inference)."""

from __future__ import annotations

import ast
import difflib

from . import narrow, subtype
from .base import Arg, q
from .displays import DisplayChecker
from .overloads import OverloadChecker
from .subtype import as_instance, infer, is_subtype, member_type, named, simplify_union, solve
from .types import (
    ANY,
    NEVER,
    AnyType,
    CallableType,
    Instance,
    Kind,
    LiteralType,
    ModuleType,
    NeverType,
    Overloaded,
    Param,
    TupleType,
    Type,
    TypedDictType,
    TypeType,
    TypeVarType,
    UnionType,
    freshen,
    has_literal,
    is_none,
    items_of,
    make_union,
    substitute,
    type_var_ids,
    widen,
)

BINOPS = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "truediv", ast.FloorDiv: "floordiv",
          ast.Mod: "mod", ast.Pow: "pow", ast.BitAnd: "and", ast.BitOr: "or", ast.BitXor: "xor",
          ast.LShift: "lshift", ast.RShift: "rshift", ast.MatMult: "matmul"}
SYMBOL = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**",
          ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^", ast.LShift: "<<", ast.RShift: ">>", ast.MatMult: "@"}
CMP = {ast.Lt: ("__lt__", "__gt__", "<"), ast.LtE: ("__le__", "__ge__", "<="), ast.Gt: ("__gt__", "__lt__", ">"),
       ast.GtE: ("__ge__", "__le__", ">=")}
CONTEXT_SENSITIVE = (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp,
                     ast.GeneratorExp, ast.Constant, ast.IfExp)


def callee_name(c: CallableType) -> str:
    return f'"{c.name}"' if c.name else "function"


class ExprChecker(OverloadChecker, DisplayChecker):
    """Expression rules. Every method takes and returns types."""

    # ------------------------------------------------------------ entry points

    def expr(self, e: ast.expr, expected: Type | None = None) -> Type:
        t = self._expr(e, expected)
        if isinstance(e, ast.Name | ast.Attribute) and not self.quiet:
            self.record(e, t)
        return t

    def _expr(self, e: ast.expr, expected: Type | None) -> Type:
        if isinstance(e, ast.Constant):
            return self.constant(e.value)
        if isinstance(e, ast.Name):
            return self.name_type(e)
        if isinstance(e, ast.Attribute):
            return self.attribute(self.expr(e.value), e.attr, e)
        if isinstance(e, ast.Call):
            return self.call(e, expected)
        if isinstance(e, ast.BinOp):
            return self.binop(e)
        if isinstance(e, ast.UnaryOp):
            return self.unary(e)
        if isinstance(e, ast.Compare):
            return self.compare(e)
        if isinstance(e, ast.BoolOp):
            return self.boolop(e, expected)
        if isinstance(e, ast.IfExp):
            return self.ifexp(e, expected)
        if isinstance(e, ast.Subscript):
            return self.subscript(e)
        if isinstance(e, ast.List):
            return self.seq_display(e, e.elts, "list", expected)
        if isinstance(e, ast.Set):
            return self.seq_display(e, e.elts, "set", expected)
        if isinstance(e, ast.Tuple):
            return self.tuple_display(e, expected)
        if isinstance(e, ast.Dict):
            return self.dict_display(e, expected)
        if isinstance(e, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            return self.comprehension(e, expected)
        if isinstance(e, ast.Lambda):
            return self.lambda_(e, expected)
        if isinstance(e, ast.JoinedStr):
            for v in e.values:
                if isinstance(v, ast.FormattedValue):
                    self.expr(v.value)
            return named("str")
        if isinstance(e, ast.NamedExpr):
            t = self.expr(e.value, self.declared.get(e.target.id))
            self.assign_name(e.target, t, e.value)
            return t
        if isinstance(e, ast.Slice):
            for part in (e.lower, e.upper, e.step):
                if part is not None:
                    self.expr(part)
            return named("slice")
        if isinstance(e, ast.Yield | ast.YieldFrom):
            want = self.declared_yield()
            if e.value is not None and want is not None and isinstance(e, ast.Yield):
                t = self.check_against(e.value, want, "misc",
                                       'Incompatible types in "yield" (actual type {got}, expected type {want})')
                self.yields.append(t)
            elif e.value is not None:
                t = self.expr(e.value)
                elem = t if isinstance(e, ast.Yield) else self.iter_elem(t, e.value)
                if want is not None and not is_subtype(elem, want):
                    self.err(e.value, "misc", f'Incompatible types in "yield from" (actual type {q(widen(elem))}, '
                             f"expected type {q(want)})")
                self.yields.append(elem)
            else:
                self.yields.append(named("NoneType"))
            return ANY
        if isinstance(e, ast.Await):
            self.expr(e.value)
            return ANY
        if isinstance(e, ast.Starred):
            self.expr(e.value)
            return ANY
        return ANY

    def declared_yield(self) -> Type | None:
        """The element type promised by an annotated generator's return type (Iterator[Y], Generator[Y, ...])."""
        if self.sig is None or self.ret_pending or not isinstance(self.sig.ret, Instance) or self.quiet:
            return None
        if self.sig.ret.info.name not in ("Iterator", "Iterable", "Generator") or not self.sig.ret.args:
            return None
        return self.sig.ret.args[0]

    def constant(self, v: object) -> Type:
        if v is None:
            return named("NoneType")
        if isinstance(v, bool):
            return LiteralType(v, named("bool"))
        if isinstance(v, int):
            return LiteralType(v, named("int"))
        if isinstance(v, str):
            return LiteralType(v, named("str"))
        if isinstance(v, bytes):
            return LiteralType(v, named("bytes"))
        if isinstance(v, float):
            return named("float")
        if isinstance(v, complex):
            return named("complex")
        return ANY

    def check_against(self, e: ast.expr, expected: Type, code: str, msg: str) -> Type:
        """Check ``e`` with ``expected`` as context and report ``msg`` if it does not fit."""
        t = self.expr(e, expected)
        if not is_subtype(t, expected):
            shown = t if has_literal(expected) else widen(t)
            self.err(e, code, msg.format(got=q(shown), want=q(expected)), self.hint(t, expected))
        return t

    def hint(self, got: Type, want: Type) -> str | None:
        if subtype.is_optional_none(got) and not subtype.is_optional_none(want):
            rest = make_union([i for i in items_of(got) if not is_none(i)])
            if is_subtype(rest, want):
                return "the value may be None: check it with `is not None` first"
        if isinstance(got, Instance) and isinstance(want, Instance) and got.info is want.info and got.args:
            return f'"{got.info.name}" is invariant: annotate the value as {q(want)} or use a covariant type such as Sequence'
        return None

    # ------------------------------------------------------------ names and attributes

    def attribute(self, obj: Type, name: str, node: ast.AST) -> Type:
        if isinstance(obj, AnyType):
            return ANY
        if isinstance(obj, ModuleType):
            if obj.name.startswith("special:"):
                return ANY
            mod = self.prog.get_module(obj.name)
            sym = mod.symbols.get(name) if mod else None
            if sym is None:
                self.err(node, "attr-defined", f'Module "{obj.name}" has no attribute "{name}"')
                return ANY
            return self.symbol_type(sym)
        if isinstance(obj, UnionType):
            outs: list[Type] = []
            missing: list[Type] = []
            for item in obj.items:
                t = self.attribute_of(item, name)
                if t is None:
                    missing.append(item)
                else:
                    outs.append(t)
            if missing:
                which = ", ".join(q(m) for m in missing)
                hint = "use `is not None` or an `if` check to narrow the union first" if any(is_none(m) for m in missing) else None
                self.err(node, "union-attr", f'Item {which} of {q(obj)} has no attribute "{name}"', hint)
            return make_union(outs) if outs else ANY
        if isinstance(obj, TypeType) and self.instance_only(obj, name):
            self.err(node, "misc", f'Cannot access instance-only attribute "{name}" on class object')
            return ANY
        t = self.attribute_of(obj, name)
        if t is None:
            self.err(node, "attr-defined", f'{q(obj)} has no attribute "{name}"', self.suggest_attr(obj, name))
            return ANY
        return t

    def instance_only(self, obj: TypeType, name: str) -> bool:
        """An attribute that only ``self.name = ...`` in a method creates does not exist on the class."""
        inst = as_instance(obj.item)
        found = inst.info.lookup(name) if inst is not None else None
        if found is None or found[1].kind != "attr":
            return False
        node, cls_node = found[1].node, found[0].node
        if isinstance(cls_node, ast.ClassDef) and any(
                isinstance(t, ast.Name) and t.id == name for s in cls_node.body if isinstance(s, ast.Assign | ast.AnnAssign)
                for t in (s.targets if isinstance(s, ast.Assign) else [s.target])):
            return False
        return isinstance(node, ast.FunctionDef) or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Attribute))

    def suggest_attr(self, obj: Type, name: str) -> str | None:
        inst = as_instance(obj.item if isinstance(obj, TypeType) else obj)
        if inst is None:
            return None
        names = {n for c in inst.info.mro() for n in c.members}
        close = difflib.get_close_matches(name, sorted(names), n=1)
        return f'did you mean "{close[0]}"?' if close else None

    def attribute_of(self, obj: Type, name: str) -> Type | None:
        if isinstance(obj, AnyType):
            return ANY
        if isinstance(obj, TypeType):
            item = obj.item
            inst = as_instance(item)
            if inst is None:
                return ANY if isinstance(item, AnyType) else None
            found = inst.info.lookup(name)
            if found is None:
                on_type = member_type(named("type"), name)
                return on_type[0] if on_type is not None else None
            owner, m = found
            self.ctx.ensure_member(owner, m)
            mapped = subtype.map_to_supertype(inst, owner)
            t = substitute(m.type, subtype.env_of(mapped)) if mapped is not None else m.type
            if m.kind == "classmethod":
                return subtype.bind_self(t, obj)
            return t
        inst = as_instance(obj)
        if inst is not None:
            found = inst.info.lookup(name)
            if found is not None and found[1].pending:
                self.ctx.ensure_member(found[0], found[1])
        r = member_type(obj, name)
        return r[0] if r is not None else None

    # ------------------------------------------------------------ calls

    def call(self, e: ast.Call, expected: Type | None) -> Type:
        special = self.special_call(e, expected)
        if special is not None:
            return special
        callee = self.expr(e.func)
        args = [Arg(a.value if isinstance(a, ast.Starred) else a, star=1 if isinstance(a, ast.Starred) else 0)
                for a in e.args]
        args += [Arg(k.value, name=k.arg, star=0 if k.arg else 2) for k in e.keywords]
        return self.call_type(callee, args, e, expected)

    def call_type(self, callee: Type, args: list[Arg], node: ast.AST, expected: Type | None) -> Type:
        if isinstance(callee, AnyType):
            for a in args:
                self.arg_type(a, None)
            return ANY
        if isinstance(callee, UnionType):
            return make_union([self.call_type(c, args, node, expected) for c in callee.items])
        if isinstance(callee, CallableType):
            ret, _ = self.call_callable(callee, args, node, expected)
            return ret
        if isinstance(callee, Overloaded):
            return self.call_overloaded(callee, args, node, expected)
        if isinstance(callee, TypeType):
            if isinstance(callee.item, TypedDictType):
                return self.typeddict_call(callee.item, args, node)
            if isinstance(callee.item, Instance) and callee.item.info.typeddict is not None:
                from .semanal import typeddict_type
                return self.typeddict_call(typeddict_type(callee.item.info), args, node)
            ctor = self.constructor(callee)
            if ctor is None:
                for a in args:
                    self.arg_type(a, None)
                return ANY if not isinstance(callee.item, Instance) else callee.item
            return self.call_type(ctor, args, node, expected)
        if isinstance(callee, Instance | TupleType | LiteralType):
            call = member_type(callee, "__call__")
            if call is not None:
                return self.call_type(call[0], args, node, expected)
        if isinstance(callee, NeverType):
            return NEVER
        self.err(node, "misc" if is_none(callee) else "operator", f"{q(callee)} not callable")
        for a in args:
            self.arg_type(a, None)
        return ANY

    def constructor(self, t: TypeType) -> Type | None:
        if isinstance(t.item, Instance) and t.item.info.is_protocol and not self.quiet:
            return None
        return constructor_of(t)


    def arg_type(self, a: Arg, ctx: Type | None) -> Type:
        if a.node is None:
            return a.type if a.type is not None else ANY
        t = self.expr(a.node, ctx)
        if a.star == 1:
            return self.iter_elem(t, a.node)
        if a.star == 2:
            return ANY
        return t

    def match_args(self, c: CallableType, args: list[Arg], node: ast.AST) -> tuple[list[tuple[Arg, Param | None]], list[str]]:
        """Pair each argument with the parameter it binds to; collect arity errors."""
        errors: list[str] = []
        pairs: list[tuple[Arg, Param | None]] = []
        if c.any_params:
            return [(a, None) for a in args], errors
        positional = [p for p in c.params if p.kind in (Kind.POS, Kind.OPT)]
        star = next((p for p in c.params if p.kind is Kind.STAR), None)
        star2 = next((p for p in c.params if p.kind is Kind.STAR2), None)
        bound: set[int] = set()
        i = 0
        loose = any(a.star for a in args)
        for a in args:
            if a.name is not None or a.star == 2:
                continue
            if a.star == 1:
                pairs.append((a, None))
                loose = True
                continue
            if i < len(positional):
                pairs.append((a, positional[i]))
                bound.add(id(positional[i]))
                i += 1
            elif star is not None:
                pairs.append((a, star))
            else:
                errors.append(f"Too many arguments for {callee_name(c)}")
                pairs.append((a, None))
        for a in args:
            if a.name is None:
                if a.star == 2:
                    pairs.append((a, None))
                continue
            p = next((p for p in c.params if p.name == a.name and p.kind not in (Kind.STAR, Kind.STAR2)
                      and not p.positional_only), None)
            if p is None:
                if star2 is not None:
                    pairs.append((a, star2))
                    continue
                errors.append(f'Unexpected keyword argument "{a.name}" for {callee_name(c)}')
                pairs.append((a, None))
                continue
            if id(p) in bound:
                errors.append(f'{callee_name(c)} gets multiple values for keyword argument "{a.name}"')
            bound.add(id(p))
            pairs.append((a, p))
        if not loose:
            missing = [p.name for p in c.params if p.kind is Kind.POS and id(p) not in bound]
            for p in c.params:
                if p.kind is Kind.KW and id(p) not in bound:
                    errors.append(f'Missing named argument "{p.name}" for {callee_name(c)}')
            if missing:
                names = ", ".join(f'"{m}"' for m in missing if m)
                errors.append(f"Missing positional argument{'s' if len(missing) > 1 else ''} {names} in call to "
                              f"{callee_name(c)}" if names else f"Too few arguments for {callee_name(c)}")
        return pairs, errors

    def call_callable(self, c: CallableType, args: list[Arg], node: ast.AST,
                      expected: Type | None) -> tuple[Type, int]:
        """Check a call; returns the result type and the number of errors found."""
        if isinstance(c.ret, TypeVarType) and not c.ret.values and any(v.id == c.ret.id for v in c.type_vars) \
                and expected is not None and not has_literal(expected) \
                and not any(isinstance(i, Instance) and i.args for i in items_of(expected)):
            # A bare type variable as the result: solving it from a plain context would only move the error
            # from the assignment to the arguments. As in mypy, generic and literal contexts are still used.
            expected = None
        start = self.error_count()
        c = freshen(c)
        pairs, arity = self.match_args(c, args, node)
        for msg in arity:
            self.err(node, "call-arg", msg)
        ids = {v.id for v in c.type_vars}
        types: dict[int, Type] = {}
        if ids:
            cons: subtype.Constraints = {}
            if expected is not None and not isinstance(expected, AnyType):
                infer(c.ret, expected, False, cons, ids)
            hint_env, _ = solve(c.type_vars, {k: [x for x in v if not x[0]] for k, v in cons.items()})
            hint_env = {k: v for k, v in hint_env.items() if not isinstance(v, AnyType)}
            deferred: list[int] = []
            for n, (a, p) in enumerate(pairs):
                if p is None:
                    types[n] = self.arg_type(a, None)
                    continue
                if not type_var_ids(p.type) & ids:
                    continue
                if isinstance(a.node, ast.Lambda):
                    deferred.append(n)
                    continue
                ctx = substitute(p.type, hint_env)
                ctx_ok = not (type_var_ids(ctx) & ids)
                if isinstance(a.node, CONTEXT_SENSITIVE) and not ctx_ok:
                    self.quiet += 1
                    try:
                        at = self.arg_type(a, None)
                    finally:
                        self.quiet -= 1
                else:
                    at = types[n] = self.arg_type(a, ctx if ctx_ok else None)
                infer(p.type, at, True, cons, ids)
            for n in deferred:
                a, p = pairs[n]
                assert p is not None
                partial, _ = solve(c.type_vars, cons)
                partial = {k: v for k, v in partial.items() if k in {i for i, lst in cons.items() if lst}}
                ctx = substitute(p.type, partial)
                self.quiet += 1
                try:
                    at = self.arg_type(a, ctx)
                finally:
                    self.quiet -= 1
                infer(p.type, at, True, cons, ids)
            env, bad = solve(c.type_vars, cons, keep_literals=expected is not None and has_literal(expected))
            for v, val in bad:
                if v.values:
                    self.err(node, "type-var", f'Value of type variable "{v.name}" of {callee_name(c)} cannot be {q(val)}')
                else:
                    self.err(node, "type-var", f'Value of type variable "{v.name}" of {callee_name(c)} cannot be {q(val)}',
                             f'"{v.name}" is bounded by {q(v.upper_bound)}')
            c2 = substitute(c, env)
            assert isinstance(c2, CallableType)
            pairs = [(a, Param(p.name, substitute(p.type, env), p.kind) if p is not None else None) for a, p in pairs]
            c = c2
        for n, (a, p) in enumerate(pairs):
            if p is None:
                if n not in types and not ids:
                    self.arg_type(a, None)
                continue
            if n in types:
                at = types[n]
            else:
                at = self.arg_type(a, p.type)
            if not is_subtype(at, p.type):
                which = f'"{a.name}"' if a.name else f"{n + 1}"
                shown = at if has_literal(p.type) else widen(at)
                self.err(a.node or node, "arg-type",
                         f"Argument {which} to {callee_name(c)} has incompatible type {q(shown)}; expected {q(p.type)}",
                         self.hint(at, p.type))
        return c.ret, self.error_count() - start

    def typeddict_call(self, td: TypedDictType, args: list[Arg], node: ast.AST) -> Type:
        given: set[str] = set()
        for a in args:
            if a.name is None:
                self.err(node, "misc", f'TypedDict "{td.name}" takes keyword arguments only')
                self.arg_type(a, None)
                continue
            want = td.get(a.name)
            given.add(a.name)
            if want is None:
                self.err(a.node or node, "typeddict-unknown-key", f'Unexpected TypedDict key "{a.name}" for "{td.name}"')
                self.arg_type(a, None)
            else:
                at = self.arg_type(a, want)
                if not is_subtype(at, want):
                    shown = at if has_literal(want) else widen(at)
                    self.err(a.node or node, "typeddict-item",
                             f'Incompatible types (expression has type {q(shown)}, TypedDict item "{a.name}" has type {q(want)})')
        missing = [k for k, _ in td.items if k not in given]
        if missing:
            self.err(node, "typeddict-item", f'Missing key{"s" if len(missing) > 1 else ""} '
                     + ", ".join(f'"{k}"' for k in missing) + f' for TypedDict "{td.name}"')
        return td

    # ------------------------------------------------------------ operators

    def binop(self, e: ast.BinOp) -> Type:
        left = self.expr(e.left)
        right = self.expr(e.right)
        return self.binop_types(left, type(e.op), right, e)

    def binop_types(self, left: Type, op: type[ast.operator], right: Type, node: ast.AST, inplace: bool = False) -> Type:
        name = BINOPS[op]
        if isinstance(left, AnyType) or isinstance(right, AnyType):
            return ANY
        if op is ast.Add and isinstance(left, TupleType) and isinstance(right, TupleType):
            if left.variadic is None and right.variadic is None:
                return TupleType(left.items + right.items)
            elems = [left.variadic or NEVER, right.variadic or NEVER, *left.items, *right.items]
            return TupleType((), simplify_union([widen(p) for p in elems]))
        outs: list[Type] = []
        for l_item in items_of(left):
            r = self.try_op(l_item, name, right, inplace)
            if r is None and isinstance(right, UnionType):
                parts = [self.try_op(l_item, name, ri, inplace) for ri in right.items]
                if all(p is not None for p in parts):
                    r = make_union([p for p in parts if p is not None])
            if r is None:
                if isinstance(left, UnionType):
                    self.err(node, "operator", f'Unsupported operand types for {SYMBOL[op]} ({q(widen(l_item))} and {q(widen(right))})',
                             f"left operand is of type {q(widen(left))}")
                else:
                    self.err(node, "operator", f"Unsupported operand types for {SYMBOL[op]} ({q(widen(l_item))} and {q(widen(right))})")
                return ANY
            outs.append(r)
        return make_union(outs)

    def try_op(self, left: Type, name: str, right: Type, inplace: bool) -> Type | None:
        if isinstance(left, AnyType) or isinstance(right, AnyType):
            return ANY
        names = ([f"__i{name}__"] if inplace else []) + [f"__{name}__"]
        for n in names:
            r = self.try_method(left, n, right)
            if r is not None:
                return r
        return self.try_method(right, f"__r{name}__", left)

    def try_method(self, obj: Type, method: str, arg: Type) -> Type | None:
        m = member_type(obj, method)
        if m is None or not isinstance(m[0], CallableType | Overloaded):
            return None
        self.quiet += 1
        try:
            items = m[0].items if isinstance(m[0], Overloaded) else (m[0],)
            matches = []
            for item in items:
                before = self.quiet_errors
                ret, errs = self.call_callable(item, [Arg(None, arg)], ast.Pass(), None)
                self.quiet_errors = before
                if errs == 0:
                    matches.append((item, ret))
            if not matches:
                return None
            best = self.best_overload([i for i, _ in matches])
            return next(r for i, r in matches if i is best)
        finally:
            self.quiet -= 1

    def unary(self, e: ast.UnaryOp) -> Type:
        t = self.expr(e.operand)
        if isinstance(e.op, ast.Not):
            return named("bool")
        if isinstance(t, LiteralType) and type(t.value) is int and isinstance(e.op, ast.USub):
            return LiteralType(-t.value, t.fallback)
        method = {ast.USub: "__neg__", ast.UAdd: "__pos__", ast.Invert: "__invert__"}[type(e.op)]
        outs: list[Type] = []
        for item in items_of(t):
            if isinstance(item, AnyType):
                outs.append(ANY)
                continue
            m = member_type(item, method)
            if m is None or not isinstance(m[0], CallableType):
                sym = {ast.USub: "-", ast.UAdd: "+", ast.Invert: "~"}[type(e.op)]
                self.err(e, "operator", f"Unsupported operand type for unary {sym} ({q(item)})")
                return ANY
            outs.append(m[0].ret)
        return make_union(outs)

    def compare(self, e: ast.Compare) -> Type:
        left = self.expr(e.left)
        for op, right_node in zip(e.ops, e.comparators, strict=True):
            right = self.expr(right_node)
            if isinstance(op, ast.In | ast.NotIn):
                if not isinstance(right, AnyType) and all(member_type(i, "__contains__") is None and
                                                          member_type(i, "__iter__") is None for i in items_of(right)):
                    self.err(right_node, "operator", f'Unsupported right operand type for in ({q(right)})')
            elif type(op) in CMP:
                method, reverse, sym = CMP[type(op)]
                for li in items_of(left):
                    ok = isinstance(li, AnyType) or self.try_method(li, method, right) is not None or all(
                        self.try_method(ri, reverse, li) is not None for ri in items_of(right))
                    if not ok:
                        self.err(e, "operator", f"Unsupported operand types for {sym} ({q(li)} and {q(right)})")
                        break
            left = right
        return named("bool")

    def boolop(self, e: ast.BoolOp, expected: Type | None) -> Type:
        saved = self.state
        parts: list[Type] = []
        try:
            for i, v in enumerate(e.values):
                t = self.expr(v, expected)
                if i == len(e.values) - 1:
                    parts.append(t)
                    break
                parts.append(narrow.falsy_part(t) if isinstance(e.op, ast.And) else narrow.truthy_part(t))
                self.state = self.narrowed(self.state, v, isinstance(e.op, ast.And))
                if self.state is None:
                    break
        finally:
            self.state = saved
        return simplify_union(parts)

    def ifexp(self, e: ast.IfExp, expected: Type | None) -> Type:
        self.expr(e.test)
        saved = self.state
        out: list[Type] = []
        try:
            for branch, pos in ((e.body, True), (e.orelse, False)):
                self.state = self.narrowed(saved, e.test, pos)
                if self.state is None:
                    if self.reporting and not self.quiet:
                        self.ctx.mark_unreachable(self.mod, branch)
                    self.state = dict(saved) if saved is not None else {}  # evaluated quietly, for its side effects
                    self.quiet += 1
                    try:
                        self.expr(branch, expected)
                    finally:
                        self.quiet -= 1
                    continue
                out.append(self.expr(branch, expected))
        finally:
            self.state = saved
        return simplify_union(out)

    def subscript(self, e: ast.Subscript) -> Type:
        base = self.expr(e.value)
        if isinstance(base, TypeType):
            if isinstance(base.item, Instance) and base.item.info.type_vars and base.item.info.typeddict is None:
                explicit = self.explicit_class(e)  # ``Box[int]`` used as a value, e.g. ``Box[int](1)``
                if explicit is not None:
                    return explicit
            self.expr(e.slice) if not isinstance(e.slice, ast.Tuple) else None
            return ANY
        if isinstance(base, ModuleType):
            return ANY
        return self.index_type(base, e.slice, e)

    def explicit_class(self, e: ast.Subscript) -> Type | None:
        from .semanal import Scope, _NotAType
        tvars = {v.name: v for v in (self.sig.type_vars if self.sig is not None else ())}
        if self.cls is not None:
            tvars.update({v.name: v for v in self.cls.type_vars})
        try:
            t = self.prog.annotation(e, Scope(self.prog, self.mod, tvars, self.cls), quiet=True)
        except _NotAType:
            return None
        return TypeType(t) if isinstance(t, Instance) else None

    def index_type(self, base: Type, index: ast.expr, node: ast.AST) -> Type:
        if isinstance(base, AnyType):
            self.expr(index)
            return ANY
        if isinstance(base, UnionType):
            return make_union([self.index_type(b, index, node) for b in base.items])
        if isinstance(base, TupleType) and base.variadic is None:
            it = self.expr(index)
            if isinstance(it, LiteralType) and type(it.value) is int:
                n = it.value
                if -len(base.items) <= n < len(base.items):
                    return base.items[n]
                self.err(node, "misc", "Tuple index out of range")
                return ANY
            if isinstance(index, ast.Slice) and all(isinstance(p, ast.Constant) or p is None
                                                    for p in (index.lower, index.upper, index.step)):
                vals = [p.value if isinstance(p, ast.Constant) and type(p.value) is int else None
                        for p in (index.lower, index.upper, index.step)]
                if all(v is None or type(v) is int for v in vals) and len(vals) == 3:
                    return TupleType(base.items[slice(vals[0], vals[1], vals[2])])
            return self.method_index(base, it, node)
        if isinstance(base, TypedDictType):
            it = self.expr(index)
            if isinstance(it, LiteralType) and isinstance(it.value, str):
                v = base.get(it.value)
                if v is None:
                    keys = [k for k, _ in base.items]
                    close = difflib.get_close_matches(it.value, keys, n=1)
                    self.err(index, "typeddict-item", f'TypedDict "{base.name}" has no key "{it.value}"',
                             f'did you mean "{close[0]}"?' if close else None)
                    return ANY
                return v
            self.err(index, "typeddict-item", 'TypedDict key must be a string literal; expected one of '
                     + "(" + ", ".join(f'"{k}"' for k, _ in base.items) + ")")
            return ANY
        return self.method_index(base, self.expr(index), node)

    def method_index(self, base: Type, it: Type, node: ast.AST) -> Type:
        m = member_type(base, "__getitem__")
        if m is None:
            self.err(node, "index", f"Value of type {q(base)} is not indexable")
            return ANY
        r = self.try_method_typed(m[0], it)
        if r is None:
            self.err(node, "index", f"Invalid index type {q(it)} for {q(base)}")
            return ANY
        return r

    def try_method_typed(self, m: Type, arg: Type) -> Type | None:
        if isinstance(m, AnyType):
            return ANY
        items = m.items if isinstance(m, Overloaded) else (m,) if isinstance(m, CallableType) else ()
        self.quiet += 1
        try:
            matches = []
            for item in items:
                before = self.quiet_errors
                ret, errs = self.call_callable(item, [Arg(None, arg)], ast.Pass(), None)
                self.quiet_errors = before
                if errs == 0:
                    matches.append((item, ret))
        finally:
            self.quiet -= 1
        if not matches:
            return None
        best = self.best_overload([i for i, _ in matches])
        return next(r for i, r in matches if i is best)

    # ------------------------------------------------------------ iteration

    def iter_elem(self, t: Type, node: ast.AST) -> Type:
        if isinstance(t, AnyType):
            return ANY
        if isinstance(t, TupleType):
            return t.variadic if t.variadic is not None else simplify_union(list(t.items))
        if isinstance(t, UnionType):
            bad = [i for i in t.items if not isinstance(i, AnyType | TupleType) and member_type(i, "__iter__") is None]
            if bad:
                self.err(node, "union-attr", f'Item {", ".join(q(b) for b in bad)} of {q(t)} has no attribute "__iter__" '
                         "(not iterable)", "use `is not None` or an `if` check to narrow the union first"
                         if any(is_none(b) for b in bad) else None)
            return make_union([self.iter_elem(i, node) for i in t.items if i not in bad])
        it = member_type(t, "__iter__")
        if it is None or not isinstance(it[0], CallableType):
            self.err(node, "attr-defined", f'{q(t)} has no attribute "__iter__" (not iterable)')
            return ANY
        nxt = member_type(it[0].ret, "__next__")
        if nxt is None or not isinstance(nxt[0], CallableType):
            return ANY
        return nxt[0].ret


def constructor_of(t: TypeType) -> Type | None:
    """The signature of calling a class object: its ``__init__`` without self, returning an instance."""
    item = t.item
    if isinstance(item, TypeVarType) and isinstance(item.upper_bound, Instance):
        # ``cls()`` with ``cls: type[Self]``: the bound's constructor, returning the variable itself
        ctor = constructor_of(TypeType(item.upper_bound))
        if isinstance(ctor, CallableType) and not ctor.type_vars:
            return CallableType(ctor.params, item, (), ctor.name, ctor.any_params, True)
        return None
    if not isinstance(item, Instance):
        return None
    info = item.info
    found = info.lookup("__init__")
    result = Instance(info, item.args if item.args and not any(isinstance(a, AnyType) for a in item.args)
                      else tuple(info.type_vars))
    if found is None:
        return CallableType((), result, tuple(info.type_vars), info.name, is_type_obj=True)
    owner, m = found
    mapped = subtype.map_to_supertype(result, owner)
    init = substitute(m.type, subtype.env_of(mapped)) if mapped is not None else m.type
    generic = tuple(info.type_vars) if result.args == tuple(info.type_vars) else ()

    def make(c: CallableType) -> CallableType:
        params = c.params[1:] if c.params else ()
        return CallableType(params, result, generic + c.type_vars, info.name, c.any_params, True)

    if isinstance(init, Overloaded):
        return Overloaded(tuple(make(c) for c in init.items))
    if isinstance(init, CallableType):
        return make(init)
    return None


subtype.constructor_of = constructor_of
