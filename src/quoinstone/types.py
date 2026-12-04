"""Type representations.

Every type is an immutable value. Class identity is carried by ``ClassInfo``
objects, which compare by identity, so ``Instance`` values hash and compare
structurally while still distinguishing two classes that share a name.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from enum import Enum

_ids = itertools.count(1)


def fresh_id() -> int:
    return next(_ids)


class Type:
    __slots__ = ()

    def __str__(self) -> str:
        return fmt(self)


@dataclass(frozen=True, slots=True)
class AnyType(Type):
    pass


@dataclass(frozen=True, slots=True)
class NeverType(Type):
    pass


@dataclass(frozen=True, slots=True)
class DeletedType(NeverType):
    """The state of a local after ``del x``: reading it fails; it vanishes from joins like ``Never``."""


DELETED = DeletedType()


@dataclass(eq=False)
class Member:
    """One attribute or method of a class."""

    name: str
    type: Type
    kind: str = "attr"  # attr, method, classmethod, staticmethod, property
    node: object = None  # the defining ast node, when there is one
    pending: bool = False  # type will be inferred when __init__ is checked
    settable: bool = True  # False for a property without a setter


@dataclass(eq=False)
class ClassInfo:
    name: str
    module: str
    bases: list[Instance] = field(default_factory=list)
    type_vars: list[TypeVarType] = field(default_factory=list)
    members: dict[str, Member] = field(default_factory=dict)
    is_protocol: bool = False
    typeddict: dict[str, Type] | None = None
    node: object = None
    dataclass_fields: list[tuple[str, Type, bool]] | None = None  # (name, type, has a default) for @dataclass
    _mro: list[ClassInfo] | None = None

    @property
    def fullname(self) -> str:
        return self.name if self.module == "builtins" else f"{self.module}.{self.name}"

    def mro(self) -> list[ClassInfo]:
        if self._mro is None:
            self._mro = c3([self], [b.info.mro() for b in self.bases])
        return self._mro

    def lookup(self, name: str) -> tuple[ClassInfo, Member] | None:
        for info in self.mro():
            m = info.members.get(name)
            if m is not None:
                return info, m
        return None

    def has_base(self, other: ClassInfo) -> bool:
        return other in self.mro()

    def __repr__(self) -> str:
        return f"<class {self.fullname}>"


def c3(head: list[ClassInfo], seqs: list[list[ClassInfo]]) -> list[ClassInfo]:
    out = list(head)
    direct = [s[0] for s in seqs if s]
    seqs = [list(s) for s in seqs if s] + [direct]
    seqs = [s for s in seqs if s]
    while seqs:
        for s in seqs:
            cand = s[0]
            if not any(cand in t[1:] for t in seqs):
                break
        else:  # inconsistent hierarchy: fall back to a depth-first order
            for s in seqs:
                for c in s:
                    if c not in out:
                        out.append(c)
            return out
        out.append(cand)
        seqs = [[c for c in s if c is not cand] for s in seqs]
        seqs = [s for s in seqs if s]
    return out


@dataclass(frozen=True, slots=True)
class Instance(Type):
    info: ClassInfo
    args: tuple[Type, ...] = ()


class Variance(Enum):
    INVARIANT = 0
    COVARIANT = 1
    CONTRAVARIANT = 2


@dataclass(frozen=True, slots=True)
class TypeVarType(Type):
    name: str
    id: int
    upper_bound: Type
    values: tuple[Type, ...] = ()
    variance: Variance = Variance.INVARIANT


@dataclass(frozen=True, slots=True)
class LiteralType(Type):
    value: int | str | bool | bytes
    fallback: Instance

    def __eq__(self, other: object) -> bool:  # Literal[1] differs from Literal[True]
        return (isinstance(other, LiteralType) and type(self.value) is type(other.value)
                and self.value == other.value and self.fallback == other.fallback)

    def __hash__(self) -> int:
        return hash((type(self.value), self.value))


@dataclass(frozen=True, slots=True)
class TupleType(Type):
    items: tuple[Type, ...]
    variadic: Type | None = None  # tuple[T, ...] when set (items is then empty)
    fallback: Instance | None = None


class Kind(Enum):
    POS = "pos"
    OPT = "opt"
    STAR = "star"
    KW = "kw"
    KW_OPT = "kw_opt"
    STAR2 = "star2"


@dataclass(frozen=True, slots=True)
class Param:
    name: str | None
    type: Type
    kind: Kind = Kind.POS
    positional_only: bool = False

    @property
    def is_optional(self) -> bool:
        return self.kind in (Kind.OPT, Kind.KW_OPT, Kind.STAR, Kind.STAR2)


@dataclass(frozen=True, slots=True)
class CallableType(Type):
    params: tuple[Param, ...]
    ret: Type
    type_vars: tuple[TypeVarType, ...] = ()
    name: str | None = None
    any_params: bool = False  # Callable[..., R]
    is_type_obj: bool = False  # the result of looking up a class's constructor


@dataclass(frozen=True, slots=True)
class Overloaded(Type):
    items: tuple[CallableType, ...]


@dataclass(frozen=True, slots=True)
class UnionType(Type):
    items: tuple[Type, ...]


@dataclass(frozen=True, slots=True)
class TypedDictType(Type):
    name: str
    items: tuple[tuple[str, Type], ...]
    fallback: Instance

    def get(self, key: str) -> Type | None:
        for k, v in self.items:
            if k == key:
                return v
        return None


@dataclass(frozen=True, slots=True)
class TypeType(Type):
    """The type of a class object, ``type[C]``."""

    item: Type


@dataclass(frozen=True, slots=True)
class ModuleType(Type):
    name: str


ANY = AnyType()
NEVER = NeverType()


def flatten(items: list[Type] | tuple[Type, ...]) -> list[Type]:
    out: list[Type] = []
    for t in items:
        if isinstance(t, UnionType):
            out.extend(flatten(t.items))
        elif not isinstance(t, NeverType):
            out.append(t)
    return out


def make_union(items: list[Type] | tuple[Type, ...]) -> Type:
    """Union of the items: nested unions flattened, duplicates and Never removed."""
    out: list[Type] = []
    for t in flatten(items):
        if t not in out:
            out.append(t)
    if not out:
        return NEVER
    if len(out) == 1:
        return out[0]
    return UnionType(tuple(out))


def items_of(t: Type) -> tuple[Type, ...]:
    if isinstance(t, UnionType):
        return t.items
    if isinstance(t, NeverType):
        return ()
    return (t,)


def is_none(t: Type) -> bool:
    return isinstance(t, Instance) and t.info.name == "NoneType" and t.info.module == "builtins"


def widen(t: Type) -> Type:
    """Replace literal types by their fallback class: Literal[1] becomes int."""
    if isinstance(t, LiteralType):
        return t.fallback
    if isinstance(t, UnionType):
        return make_union([widen(i) for i in t.items])
    if isinstance(t, TupleType) and t.variadic is None:
        return TupleType(tuple(widen(i) for i in t.items), None, t.fallback)
    return t


def has_literal(t: Type) -> bool:
    return any(isinstance(i, LiteralType) for i in items_of(t))


def substitute(t: Type, env: dict[int, Type]) -> Type:
    if not env:
        return t
    if isinstance(t, TypeVarType):
        return env.get(t.id, t)
    if isinstance(t, Instance):
        return Instance(t.info, tuple(substitute(a, env) for a in t.args)) if t.args else t
    if isinstance(t, UnionType):
        return make_union([substitute(i, env) for i in t.items])
    if isinstance(t, TupleType):
        return TupleType(tuple(substitute(i, env) for i in t.items),
                         substitute(t.variadic, env) if t.variadic is not None else None, t.fallback)
    if isinstance(t, CallableType):
        return CallableType(tuple(Param(p.name, substitute(p.type, env), p.kind, p.positional_only) for p in t.params),
                            substitute(t.ret, env), tuple(v for v in t.type_vars if v.id not in env), t.name,
                            t.any_params, t.is_type_obj)
    if isinstance(t, Overloaded):
        return Overloaded(tuple(substitute(i, env) for i in t.items))  # type: ignore[misc]
    if isinstance(t, TypeType):
        return TypeType(substitute(t.item, env))
    if isinstance(t, TypedDictType):
        return TypedDictType(t.name, tuple((k, substitute(v, env)) for k, v in t.items), t.fallback)
    return t


def type_var_ids(t: Type, out: set[int] | None = None) -> set[int]:
    out = set() if out is None else out
    if isinstance(t, TypeVarType):
        out.add(t.id)
    elif isinstance(t, Instance):
        for a in t.args:
            type_var_ids(a, out)
    elif isinstance(t, UnionType):
        for i in t.items:
            type_var_ids(i, out)
    elif isinstance(t, TupleType):
        for i in t.items:
            type_var_ids(i, out)
        if t.variadic is not None:
            type_var_ids(t.variadic, out)
    elif isinstance(t, CallableType):
        for p in t.params:
            type_var_ids(p.type, out)
        type_var_ids(t.ret, out)
    elif isinstance(t, TypeType):
        type_var_ids(t.item, out)
    return out


def freshen(c: CallableType) -> CallableType:
    """Give a generic callable's type variables new identities for one call."""
    if not c.type_vars:
        return c
    env: dict[int, Type] = {}
    new: list[TypeVarType] = []
    for v in c.type_vars:
        nv = TypeVarType(v.name, fresh_id(), v.upper_bound, v.values, v.variance)
        env[v.id] = nv
        new.append(nv)
    out = substitute(c, env)
    assert isinstance(out, CallableType)
    return CallableType(out.params, out.ret, tuple(new), out.name, out.any_params, out.is_type_obj)


def _lit(v: object) -> str:
    return repr(v)


def fmt(t: Type) -> str:
    if isinstance(t, AnyType):
        return "Any"
    if isinstance(t, NeverType):
        return "Never"
    if isinstance(t, Instance):
        if is_none(t):
            return "None"
        if t.args:
            return f"{t.info.name}[{', '.join(fmt(a) for a in t.args)}]"
        return t.info.name
    if isinstance(t, LiteralType):
        return f"Literal[{_lit(t.value)}]"
    if isinstance(t, UnionType):
        lits = [i for i in t.items if isinstance(i, LiteralType)]
        rest = [fmt(i) for i in t.items if not isinstance(i, LiteralType)]
        parts = ([f"Literal[{', '.join(_lit(i.value) for i in lits)}]"] if lits else []) + rest
        if any(is_none(i) for i in t.items):  # None goes last, as the reader expects
            parts = [p for p in parts if p != "None"] + ["None"]
        return " | ".join(parts)
    if isinstance(t, TupleType):
        if t.variadic is not None:
            return f"tuple[{fmt(t.variadic)}, ...]"
        if not t.items:
            return "tuple[()]"
        return f"tuple[{', '.join(fmt(i) for i in t.items)}]"
    if isinstance(t, CallableType):
        if t.any_params:
            return f"Callable[..., {fmt(t.ret)}]"
        parts = []
        for p in t.params:
            ty = fmt(p.type)
            if p.kind is Kind.STAR:
                parts.append(f"*{p.name}: {ty}")
            elif p.kind is Kind.STAR2:
                parts.append(f"**{p.name}: {ty}")
            elif p.name and not p.positional_only:
                parts.append(f"{p.name}: {ty}" + (" = ..." if p.is_optional else ""))
            else:
                parts.append(ty + (" = ..." if p.is_optional else ""))
        tv = f"[{', '.join(v.name for v in t.type_vars)}] " if t.type_vars else ""
        return f"def {tv}({', '.join(parts)}) -> {fmt(t.ret)}"
    if isinstance(t, Overloaded):
        return "Overload(" + ", ".join(fmt(i) for i in t.items) + ")"
    if isinstance(t, TypeVarType):
        return t.name
    if isinstance(t, TypedDictType):
        return t.name
    if isinstance(t, TypeType):
        return f"type[{fmt(t.item)}]"
    if isinstance(t, ModuleType):
        return f"Module {t.name}"
    return repr(t)
