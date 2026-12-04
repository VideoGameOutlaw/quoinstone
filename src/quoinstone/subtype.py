"""Subtyping, member lookup, union simplification and type-variable inference."""

from __future__ import annotations

from collections.abc import Callable

from .types import (
    ANY,
    NEVER,
    AnyType,
    CallableType,
    ClassInfo,
    Instance,
    Kind,
    LiteralType,
    Member,
    NeverType,
    Overloaded,
    TupleType,
    Type,
    TypedDictType,
    TypeType,
    TypeVarType,
    UnionType,
    Variance,
    has_literal,
    is_none,
    items_of,
    make_union,
    substitute,
    type_var_ids,
    widen,
)

SELF_ID = 0  # identity of the special ``Self`` type variable

# Filled by the stub loader: the builtins classes that the rules below need.
BUILTINS: dict[str, ClassInfo] = {}

def _no_constructor(t: TypeType) -> Type | None:
    return None


# Set by the expression checker: turns a class object into its constructor signature.
constructor_of: Callable[[TypeType], Type | None] = _no_constructor


def named(name: str, *args: Type) -> Instance:
    info = BUILTINS[name]
    if not args and info.type_vars:
        args = tuple(ANY for _ in info.type_vars)
    return Instance(info, args)


def tuple_fallback(t: TupleType) -> Instance:
    if t.variadic is not None:
        return named("tuple", t.variadic)
    return named("tuple", simplify_union([widen(i) for i in t.items]) if t.items else NEVER)


def as_instance(t: Type) -> Instance | None:
    """The nominal class that carries the members of ``t``."""
    if isinstance(t, Instance):
        return t
    if isinstance(t, LiteralType):
        return t.fallback
    if isinstance(t, TupleType):
        return tuple_fallback(t)
    if isinstance(t, TypedDictType):
        return t.fallback
    if isinstance(t, CallableType | Overloaded):
        return named("function")
    if isinstance(t, TypeType):
        return named("type")
    if isinstance(t, TypeVarType):
        return as_instance(t.upper_bound)
    return None


def env_of(inst: Instance) -> dict[int, Type]:
    return {v.id: a for v, a in zip(inst.info.type_vars, inst.args, strict=False)}


def map_to_supertype(inst: Instance, target: ClassInfo) -> Instance | None:
    if inst.info is target:
        return inst
    if not inst.info.has_base(target):
        return None
    env = env_of(inst)
    for base in inst.info.bases:
        b = substitute(base, env)
        assert isinstance(b, Instance)
        if b.info.has_base(target):
            return map_to_supertype(b, target)
    return None


def bind_self(t: Type, self_type: Type) -> Type:
    """Drop the first parameter of a method and resolve ``Self``."""
    if isinstance(t, Overloaded):
        return Overloaded(tuple(bind_self(i, self_type) for i in t.items))  # type: ignore[misc]
    if not isinstance(t, CallableType) or not t.params:
        return t
    env: dict[int, Type] = {SELF_ID: self_type.item if isinstance(self_type, TypeType) else self_type}
    first = t.params[0].type
    if isinstance(first, TypeVarType) and any(v.id == first.id for v in t.type_vars):
        env[first.id] = self_type
    out = substitute(CallableType(t.params[1:], t.ret, t.type_vars, t.name, t.any_params), env)
    return out


def member_type(t: Type, name: str) -> tuple[Type, Member] | None:
    """Type of ``t.name``, bound to ``t`` when it is a method."""
    inst = as_instance(t)
    if inst is None:
        return None
    found = inst.info.lookup(name)
    if found is None:
        return None
    owner, m = found
    mapped = map_to_supertype(inst, owner)
    typ = substitute(m.type, env_of(mapped)) if mapped is not None else m.type
    self_type = t if not isinstance(t, TypeVarType) else t
    if m.kind in ("method", "classmethod"):
        typ = bind_self(typ, self_type if m.kind == "method" else TypeType(self_type))
    elif m.kind == "property" and isinstance(typ, CallableType):
        typ = substitute(typ.ret, {SELF_ID: self_type})
    elif m.kind == "staticmethod":
        pass
    else:
        typ = substitute(typ, {SELF_ID: self_type})
    return typ, m


# ---------------------------------------------------------------- subtyping

_assumed: list[tuple[Type, Type]] = []


def _promotes(s: ClassInfo, t: ClassInfo) -> bool:
    if s.module != "builtins" or t.module != "builtins":
        return False
    return (s.name, t.name) in {("int", "float"), ("int", "complex"), ("float", "complex"), ("bool", "float"),
                                ("bool", "complex")}


def is_subtype(s: Type, t: Type) -> bool:
    if s is t or s == t:
        return True
    if isinstance(t, AnyType) or isinstance(s, AnyType) or isinstance(s, NeverType):
        return True
    if isinstance(s, UnionType):
        return all(is_subtype(i, t) for i in s.items)
    if isinstance(t, Instance) and t.info.name == "object" and t.info.module == "builtins":
        return True
    if isinstance(s, TypeVarType):
        if isinstance(t, TypeVarType) and t.id == s.id:
            return True
        if s.values:
            return all(is_subtype(v, t) for v in s.values)
        return is_subtype(s.upper_bound, t)
    if isinstance(t, UnionType):
        if any(is_subtype(s, i) for i in t.items):
            return True
        if isinstance(s, Instance) and s.info.name == "bool" and s.info.module == "builtins":
            return all(any(is_subtype(LiteralType(v, s), i) for i in t.items) for v in (True, False))
        return False
    if isinstance(t, TypeVarType) or isinstance(t, NeverType):
        return False
    if isinstance(s, LiteralType):
        if isinstance(t, LiteralType):
            return s == t
        return is_subtype(s.fallback, t)
    if isinstance(t, LiteralType):
        return False
    if isinstance(s, TupleType):
        if isinstance(t, TupleType):
            if t.variadic is not None:
                if s.variadic is not None:
                    return is_subtype(s.variadic, t.variadic)
                return all(is_subtype(i, t.variadic) for i in s.items)
            if s.variadic is not None:
                return False
            return len(s.items) == len(t.items) and all(is_subtype(a, b) for a, b in zip(s.items, t.items, strict=True))
        return is_subtype(tuple_fallback(s), t)
    if isinstance(s, TypedDictType):
        if isinstance(t, TypedDictType):
            for k, v in t.items:
                sv = s.get(k)
                if sv is None or not (is_subtype(sv, v) and is_subtype(v, sv)):
                    return False
            return True
        return is_subtype(s.fallback, t)
    if isinstance(t, TypedDictType):
        return False
    if isinstance(t, CallableType):
        if isinstance(s, CallableType):
            return is_callable_subtype(s, t)
        if isinstance(s, Overloaded):
            return any(is_callable_subtype(i, t) for i in s.items)
        if isinstance(s, TypeType):
            ctor = constructor_of(s)
            return ctor is not None and is_subtype(ctor, t)
        if isinstance(s, Instance):
            call = member_type(s, "__call__")
            return call is not None and is_subtype(call[0], t)
        return False
    if isinstance(t, Overloaded):
        return all(is_subtype(s, i) for i in t.items)
    if isinstance(t, TypeType):
        if isinstance(s, TypeType):
            return is_subtype(s.item, t.item)
        return False
    if isinstance(t, TupleType):
        return False
    if isinstance(t, Instance):
        if isinstance(s, TypeType):
            return t.info.name in ("type", "object") or is_subtype(named("type"), t)
        if isinstance(s, CallableType | Overloaded):
            if t.info.is_protocol:
                return _implements(s, t)
            return is_subtype(named("function"), t)
        if not isinstance(s, Instance):
            return False
        if _promotes(s.info, t.info):
            return True
        mapped = map_to_supertype(s, t.info)
        if mapped is None:
            return t.info.is_protocol and _implements(s, t)
        if not t.args:
            return True
        for v, a, b in zip(t.info.type_vars, mapped.args, t.args, strict=False):
            if v.variance is Variance.COVARIANT:
                ok = is_subtype(a, b)
            elif v.variance is Variance.CONTRAVARIANT:
                ok = is_subtype(b, a)
            else:
                ok = is_equivalent(a, b)
            if not ok:
                return False
        return True
    return False


def is_equivalent(a: Type, b: Type) -> bool:
    return is_subtype(a, b) and is_subtype(b, a)


def protocol_members(info: ClassInfo) -> list[str]:
    names: list[str] = []
    for c in info.mro():
        if not c.is_protocol:
            continue
        for n in c.members:
            if n not in names and n not in ("__init__", "__class_getitem__"):
                names.append(n)
    return names


def _implements(s: Type, proto: Instance) -> bool:
    key = (s, proto)
    if key in _assumed:
        return True
    _assumed.append(key)
    try:
        for name in protocol_members(proto.info):
            want = member_type(proto, name)
            assert want is not None
            if name == "__call__" and isinstance(s, CallableType | Overloaded):
                have: tuple[Type, Member] | None = (s, want[1])
            else:
                have = member_type(s, name)
            if have is None:
                return False
            if not is_subtype(have[0], want[0]):
                return False
            if want[1].kind == "attr":
                # A settable protocol attribute can be written through the protocol: the implementation must
                # accept writes (no read-only property) and the type is invariant (PEP 544, as in mypy).
                if not have[1].settable:
                    return False
                if have[1].kind == "attr" and not is_subtype(want[0], have[0]):
                    return False
        return True
    finally:
        _assumed.pop()


def is_callable_subtype(s: CallableType, t: CallableType) -> bool:
    if s.type_vars:
        s = instantiate_against(s, t)
    if not is_subtype(s.ret, t.ret):
        return False
    if t.any_params or s.any_params:
        return True
    s_pos = [p for p in s.params if p.kind in (Kind.POS, Kind.OPT)]
    s_star = next((p for p in s.params if p.kind is Kind.STAR), None)
    s_star2 = next((p for p in s.params if p.kind is Kind.STAR2), None)
    t_pos = [p for p in t.params if p.kind in (Kind.POS, Kind.OPT)]
    for i, tp in enumerate(t_pos):
        if i < len(s_pos):
            sp = s_pos[i]
            if tp.kind is Kind.OPT and sp.kind is Kind.POS:
                return False
        elif s_star is not None:
            sp = s_star
        else:
            return False
        if not is_subtype(tp.type, sp.type):
            return False
    for sp in s_pos[len(t_pos):]:
        if sp.kind is Kind.POS:
            return False
    t_star = next((p for p in t.params if p.kind is Kind.STAR), None)
    if t_star is not None and (s_star is None or not is_subtype(t_star.type, s_star.type)):
        return False
    for tp in t.params:
        if tp.kind in (Kind.KW, Kind.KW_OPT):
            match = next((p for p in s.params if p.name == tp.name and p.kind is not Kind.STAR), None)
            if match is None:
                if s_star2 is None:
                    return False
                match = s_star2
            if not is_subtype(tp.type, match.type):
                return False
    for sp in s.params:
        if sp.kind is Kind.KW and not any(p.name == sp.name for p in t.params):
            return False
    return True


def instantiate_against(s: CallableType, t: CallableType) -> CallableType:
    ids = {v.id for v in s.type_vars}
    cons: Constraints = {}
    for sp, tp in zip(s.params, t.params, strict=False):
        infer(sp.type, tp.type, True, cons, ids)
    infer(s.ret, t.ret, False, cons, ids)
    env, _ = solve(s.type_vars, cons)
    out = substitute(CallableType(s.params, s.ret, (), s.name, s.any_params), env)
    assert isinstance(out, CallableType)
    return out


# ---------------------------------------------------------------- joins

def _nominal_proper_subtype(a: Type, b: Type) -> bool:
    if isinstance(a, LiteralType):
        return a.fallback == b or (isinstance(b, Instance) and _nominal_proper_subtype(a.fallback, b))
    if isinstance(a, Instance) and isinstance(b, Instance) and a.info is not b.info:
        if b.info.name == "object" and b.info.module == "builtins":
            return False  # keep object visible next to its subclasses only when asked
        return not b.info.is_protocol and a.info.has_base(b.info) and is_subtype(a, b)
    return False


def simplify_union(items: list[Type] | tuple[Type, ...]) -> Type:
    """Union with members dropped when another member nominally contains them."""
    u = make_union(items)
    if not isinstance(u, UnionType):
        return u
    keep = [x for x in u.items if not any(y is not x and _nominal_proper_subtype(x, y) for y in u.items)]
    lits = [x for x in keep if isinstance(x, LiteralType) and isinstance(x.value, bool)]
    if len(lits) == 2:
        boolean = lits[0].fallback
        at = keep.index(lits[0])
        keep = [x for x in keep if x not in lits]
        keep.insert(at, boolean)
    return make_union(keep)


def promote_join(items: list[Type]) -> Type:
    """Union for inferred element types, with int absorbed by float and float by complex."""
    u = simplify_union(items)
    names = {i.info.name for i in items_of(u) if isinstance(i, Instance) and i.info.module == "builtins"}
    drop = set()
    if "float" in names or "complex" in names:
        drop |= {"int", "bool"}
    if "complex" in names:
        drop.add("float")
    if not drop:
        return u
    return make_union([i for i in items_of(u) if not (isinstance(i, Instance) and i.info.module == "builtins"
                                                     and i.info.name in drop)])


# ---------------------------------------------------------------- inference

Constraints = dict[int, list[tuple[bool, Type]]]  # (actual is a subtype of the variable, type)


def infer(template: Type, actual: Type, lower: bool, cons: Constraints, ids: set[int]) -> None:
    """Collect constraints so that ``actual <: template`` (``lower``) or ``template <: actual``."""
    if not ids:
        return
    if isinstance(template, TypeVarType) and template.id in ids:
        cons.setdefault(template.id, []).append((lower, actual))
        return
    if isinstance(actual, AnyType):
        for i in type_var_ids(template) & ids:
            cons.setdefault(i, []).append((lower, ANY))
        return
    if isinstance(template, UnionType):
        bare = [i for i in template.items if isinstance(i, TypeVarType) and i.id in ids]
        rest = [i for i in template.items if i not in bare]
        left: list[Type] = []
        for a in items_of(actual):
            if any(is_subtype(a, r) for r in rest if not type_var_ids(r) & ids):
                continue
            matched = False
            for r in rest:
                if type_var_ids(r) & ids and _same_shape(r, a):
                    infer(r, a, lower, cons, ids)
                    matched = True
                    break
            if not matched:
                left.append(a)
        if len(bare) == 1:
            cons.setdefault(bare[0].id, []).append((lower, make_union(left)))
        return
    if isinstance(actual, UnionType) and lower:
        for a in actual.items:
            infer(template, a, lower, cons, ids)
        return
    if isinstance(template, Instance):
        inst = as_instance(actual) if not isinstance(actual, CallableType | Overloaded | TypeType) else None
        if isinstance(actual, CallableType | Overloaded) and template.info.is_protocol:
            call = member_type(template, "__call__")
            if call is not None:
                infer(call[0], actual, lower, cons, ids)
            return
        if inst is None:
            return
        if lower:
            mapped = map_to_supertype(inst, template.info)
            if mapped is None and template.info.is_protocol:
                for name in protocol_members(template.info):
                    want = member_type(template, name)
                    have = member_type(actual, name)
                    if want is not None and have is not None:
                        infer(want[0], have[0], lower, cons, ids)
                return
            pairs = (template, mapped)
        else:
            up = map_to_supertype(template, inst.info)
            if up is None:
                return
            pairs = (up, inst)
        tmpl, act = pairs
        if act is None:
            return
        for v, ta, aa in zip(tmpl.info.type_vars, tmpl.args, act.args, strict=False):
            if v.variance is Variance.COVARIANT:
                infer(ta, aa, lower, cons, ids)
            elif v.variance is Variance.CONTRAVARIANT:
                infer(ta, aa, not lower, cons, ids)
            else:
                infer(ta, aa, True, cons, ids)
                infer(ta, aa, False, cons, ids)
        return
    if isinstance(template, TupleType):
        if isinstance(actual, TupleType):
            if template.variadic is not None:
                for a in (actual.items if actual.variadic is None else (actual.variadic,)):
                    infer(template.variadic, a, lower, cons, ids)
            elif actual.variadic is None:
                for t_i, a_i in zip(template.items, actual.items, strict=False):
                    infer(t_i, a_i, lower, cons, ids)
        return
    if isinstance(template, CallableType):
        if isinstance(actual, TypeType):
            ctor = constructor_of(actual)
            if ctor is None:
                return
            actual = ctor
        if isinstance(actual, Overloaded):
            actual = actual.items[0]
        if isinstance(actual, Instance):
            call = member_type(actual, "__call__")
            if call is None:
                return
            actual = call[0]
        if isinstance(actual, CallableType):
            if actual.type_vars:  # a generic function passed as a value: its own variables become Any
                erased = substitute(actual, {v.id: ANY for v in actual.type_vars})
                assert isinstance(erased, CallableType)
                actual = erased
            if not actual.any_params:
                for tp, ap in zip(template.params, actual.params, strict=False):
                    infer(tp.type, ap.type, not lower, cons, ids)
            infer(template.ret, actual.ret, lower, cons, ids)
        return
    if isinstance(template, TypeType) and isinstance(actual, TypeType):
        infer(template.item, actual.item, lower, cons, ids)


def _same_shape(template: Type, actual: Type) -> bool:
    if isinstance(template, Instance):
        inst = as_instance(actual)
        return inst is not None and inst.info.has_base(template.info)
    if isinstance(template, TupleType):
        return isinstance(actual, TupleType)
    if isinstance(template, CallableType):
        return isinstance(actual, CallableType | Overloaded | TypeType)
    return False


def solve(tvars: tuple[TypeVarType, ...] | list[TypeVarType], cons: Constraints,
          keep_literals: bool = False) -> tuple[dict[int, Type], list[tuple[TypeVarType, Type]]]:
    """Pick a type for each variable; report values that break a bound or constraint list."""
    env: dict[int, Type] = {}
    bad: list[tuple[TypeVarType, Type]] = []
    for v in tvars:
        cs = cons.get(v.id, [])
        lowers = [t for low, t in cs if low]
        uppers = [t for low, t in cs if not low]
        context = [u for u in uppers if not isinstance(u, AnyType)]
        if context:
            sol = context[0]  # the expected type (or an invariant position) decides; arguments are checked against it
        elif lowers:
            if keep_literals or any(has_literal(u) for u in uppers):
                sol = simplify_union(lowers)
            else:
                sol = promote_join([widen(t) for t in lowers])
            if any(isinstance(x, AnyType) for x in items_of(sol)):
                sol = ANY
        elif uppers:
            sol = uppers[0]
        else:
            sol = ANY
        if v.values:
            if not isinstance(sol, AnyType):
                choice = next((val for val in v.values if is_subtype(sol, val)), None)
                if choice is None:
                    bad.append((v, sol))
                else:
                    sol = choice
        elif not is_subtype(sol, v.upper_bound):
            bad.append((v, sol))
        env[v.id] = sol
    return env, bad


def is_optional_none(t: Type) -> bool:
    return any(is_none(i) for i in items_of(t))
