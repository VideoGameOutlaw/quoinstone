"""Type narrowing for one atomic condition and one polarity, and the edge transfer function."""

from __future__ import annotations

import ast

from . import cfg as cfgmod
from .base import CheckerBase
from .subtype import as_instance, is_subtype, member_type, named, simplify_union
from .types import (
    ANY,
    AnyType,
    CallableType,
    Instance,
    LiteralType,
    NeverType,
    Overloaded,
    TupleType,
    Type,
    TypedDictType,
    TypeType,
    TypeVarType,
    is_none,
    items_of,
    make_union,
)

State = dict[str, Type]


def join_states(a: State | None, b: State | None) -> State | None:
    if a is None:
        return None if b is None else dict(b)
    if b is None:
        return dict(a)
    out = dict(a)
    for k, v in b.items():
        out[k] = simplify_union([out[k], v]) if k in out and out[k] != v else v
    return out


def isinstance_narrow(t: Type, classes: list[Type], positive: bool) -> Type:
    """``isinstance(x, C)``: keep what may be a C (positive) or what may not be one (negative)."""
    out: list[Type] = []
    for item in _expand(t):
        if positive:
            for c in classes:
                if isinstance(item, AnyType):
                    out.append(c)
                elif is_subtype(item, c):
                    out.append(item)
                elif _could_be(c, item):
                    out.append(c)
        else:
            if not any(is_subtype(item, c) and not isinstance(item, AnyType) for c in classes):
                out.append(item)
    return make_union(out)


def _expand(t: Type) -> tuple[Type, ...]:
    return items_of(t)


def _could_be(c: Type, item: Type) -> bool:
    """Whether an instance of class ``c`` may also be an ``item`` (c is a subclass of it)."""
    if not isinstance(c, Instance):
        return False
    if isinstance(item, TypeVarType):
        return is_subtype(c, item.upper_bound)
    if isinstance(item, Instance) and item.info.is_protocol:
        return True
    inst = as_instance(item)
    return inst is not None and c.info.has_base(inst.info)


def none_narrow(t: Type, positive: bool) -> Type:
    """``x is None`` (positive) or ``x is not None`` (negative)."""
    out: list[Type] = []
    for item in items_of(t):
        if isinstance(item, AnyType):
            out.append(named("NoneType") if positive else item)
        elif is_none(item):
            if positive:
                out.append(item)
        elif positive:
            if isinstance(item, Instance) and item.info.name == "object" and item.info.module == "builtins":
                out.append(named("NoneType"))
            elif isinstance(item, TypeVarType) and is_subtype(named("NoneType"), item.upper_bound):
                out.append(named("NoneType"))
        else:
            out.append(item)
    return make_union(out)


def literal_narrow(t: Type, lit: LiteralType | Instance, positive: bool) -> Type:
    """``x == lit`` where ``lit`` is a literal type or None. Only literal members and None are narrowed."""
    out: list[Type] = []
    for item in items_of(t):
        if isinstance(item, LiteralType):
            if (item == lit) == positive:
                out.append(item)
        elif is_none(item):
            if is_none(lit) == positive:
                out.append(item)
        else:
            out.append(item)
    return make_union(out)


_FALSY = (0, "", b"", False)


def can_be_falsy(t: Type) -> bool:
    if isinstance(t, LiteralType):
        return t.value in _FALSY and type(t.value) in (int, str, bytes, bool)
    if is_none(t) or isinstance(t, AnyType):
        return True
    if isinstance(t, TupleType):
        return t.variadic is not None or not t.items
    if isinstance(t, CallableType | Overloaded | TypeType | TypedDictType):
        return isinstance(t, TypedDictType)
    if isinstance(t, TypeVarType):
        return any(can_be_falsy(i) for i in items_of(t.upper_bound)) if not t.values else any(can_be_falsy(v) for v in t.values)
    inst = as_instance(t)
    if inst is None:
        return True
    if inst.info.name == "object" and inst.info.module == "builtins":
        return True
    return inst.info.lookup("__bool__") is not None or inst.info.lookup("__len__") is not None


def can_be_truthy(t: Type) -> bool:
    if isinstance(t, LiteralType):
        return t.value not in _FALSY or type(t.value) not in (int, str, bytes, bool)
    if is_none(t):
        return False
    if isinstance(t, TupleType):
        return bool(t.items) or t.variadic is not None
    return True


def truthy_narrow(t: Type, positive: bool) -> Type:
    out: list[Type] = []
    for item in items_of(t):
        if isinstance(item, AnyType):
            out.append(item)
            continue
        if isinstance(item, Instance) and item.info.name == "bool" and item.info.module == "builtins":
            out.append(LiteralType(positive, item))
            continue
        if positive and can_be_truthy(item):
            out.append(item)
        elif not positive and can_be_falsy(item):
            out.append(item)
    return make_union(out)


def falsy_part(t: Type) -> Type:
    return truthy_narrow(t, False)


def truthy_part(t: Type) -> Type:
    return truthy_narrow(t, True)


class NarrowingChecker(CheckerBase):
    """Conditions to narrowed states: the transfer function applied on CFG edges."""

    def narrowed(self, state: State | None, cond: ast.expr, positive: bool) -> State | None:
        """The state after ``cond`` evaluated to ``positive``; None when that cannot happen."""
        if state is None:
            return None
        if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
            return self.narrowed(state, cond.operand, not positive)
        if isinstance(cond, ast.BoolOp):
            conj = isinstance(cond.op, ast.And)
            if conj == positive:
                s: State | None = state
                for v in cond.values:
                    s = self.narrowed(s, v, positive)
                return s
            out: State | None = None
            s = state
            for v in cond.values:
                out = join_states(out, self.narrowed(s, v, positive))
                s = self.narrowed(s, v, not positive)
            return out
        truth = cfgmod.const_truth(cond)
        if truth is not None:
            return state if truth == positive else None
        name, new = self.narrow_one(state, cond, positive)
        if name is None:
            return state
        if isinstance(new, NeverType):
            return None
        out = dict(state)
        out[name] = new
        return out

    def _cur(self, state: State, e: ast.expr) -> tuple[str | None, Type]:
        if isinstance(e, ast.NamedExpr):
            e = e.target
        if isinstance(e, ast.Name) and e.id in self.locals and e.id in state:
            return e.id, state[e.id]
        return None, ANY

    def narrow_one(self, state: State, cond: ast.expr, positive: bool) -> tuple[str | None, Type]:
        saved, self.state = self.state, state
        self.quiet += 1
        try:
            if isinstance(cond, ast.Call) and isinstance(cond.func, ast.Name) and cond.func.id == "isinstance" \
                    and len(cond.args) == 2:
                name, cur = self._cur(state, cond.args[0])
                if name is None:
                    return None, ANY
                classes = self._class_list(self.expr(cond.args[1]))
                if classes is None:
                    return None, ANY
                return name, isinstance_narrow(cur, classes, positive)
            if isinstance(cond, ast.Call) and isinstance(cond.func, ast.Name) and cond.func.id == "callable" \
                    and len(cond.args) == 1:
                name, cur = self._cur(state, cond.args[0])
                if name is None:
                    return None, ANY
                keep = [i for i in items_of(cur) if isinstance(i, CallableType | Overloaded | TypeType | AnyType)
                        or (member_type(i, "__call__") is not None) == positive or
                        (isinstance(i, Instance) and i.info.name == "object")]
                if positive:
                    return name, make_union(keep)
                return name, make_union([i for i in items_of(cur) if not isinstance(i, CallableType | Overloaded | TypeType)])
            if isinstance(cond, ast.Compare) and len(cond.ops) == 1:
                op, right = cond.ops[0], cond.comparators[0]
                name, cur = self._cur(state, cond.left)
                if name is None:
                    return None, ANY
                if isinstance(op, ast.Is | ast.IsNot) and isinstance(right, ast.Constant) and right.value is None:
                    return name, none_narrow(cur, positive == isinstance(op, ast.Is))
                if isinstance(op, ast.In | ast.NotIn) and positive == isinstance(op, ast.In):
                    # ``x in xs`` with elements that are never None: x is not None either (as in mypy)
                    ct = self.expr(right)
                    elem = self.iter_elem(ct, right) if not isinstance(ct, AnyType) else ANY
                    if isinstance(elem, AnyType) or any(is_none(i) or isinstance(i, AnyType) for i in items_of(elem)):
                        return None, ANY
                    return name, none_narrow(cur, False)
                if isinstance(op, ast.Eq | ast.NotEq | ast.Is | ast.IsNot):
                    rt = self.expr(right)
                    if isinstance(rt, LiteralType) or (isinstance(rt, Instance) and is_none(rt)):
                        pos = positive == isinstance(op, ast.Eq | ast.Is)
                        return name, literal_narrow(cur, rt, pos)
                return None, ANY
            name, cur = self._cur(state, cond)
            if name is None:
                return None, ANY
            return name, truthy_narrow(cur, positive)
        finally:
            self.quiet -= 1
            self.state = saved

    def _class_list(self, t: Type) -> list[Type] | None:
        if isinstance(t, TypeType):
            item = t.item
            if isinstance(item, Instance) and item.info.type_vars and not item.args:
                item = Instance(item.info, tuple(ANY for _ in item.info.type_vars))
            if isinstance(item, Instance) and item.args and all(isinstance(a, TypeVarType) for a in item.args):
                item = Instance(item.info, tuple(ANY for _ in item.args))
            return [item]
        if isinstance(t, TupleType):
            out: list[Type] = []
            for i in t.items:
                sub = self._class_list(i)
                if sub is None:
                    return None
                out.extend(sub)
            return out
        return None
