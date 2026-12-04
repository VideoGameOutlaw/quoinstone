"""Semantic analysis: symbol tables, classes, signatures and annotations."""

from __future__ import annotations

import ast
import importlib.util
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from . import subtype
from .diagnostics import Diagnostic, span
from .subtype import SELF_ID, named
from .types import (
    ANY,
    NEVER,
    CallableType,
    ClassInfo,
    Instance,
    Kind,
    LiteralType,
    Member,
    ModuleType,
    Overloaded,
    Param,
    TupleType,
    Type,
    TypedDictType,
    TypeType,
    TypeVarType,
    Variance,
    fresh_id,
    make_union,
    substitute,
)

STUB_DIR = Path(__file__).parent / "stubs"
FuncDef = ast.FunctionDef | ast.AsyncFunctionDef
SPECIAL = {
    "Any", "Union", "Optional", "Literal", "Callable", "TypeVar", "Generic", "Protocol", "TypedDict", "overload",
    "cast", "reveal_type", "assert_type", "assert_never", "Never", "NoReturn", "Self", "List", "Dict", "Set",
    "Tuple", "Type", "FrozenSet", "TYPE_CHECKING", "dataclass", "final", "Final", "ClassVar",
}
ABC_NAMES = {
    "Iterable", "Iterator", "Sequence", "MutableSequence", "Mapping", "MutableMapping", "AbstractSet", "MutableSet",
    "Sized", "Hashable", "Container", "Collection", "Reversible", "SupportsAbs", "SupportsInt", "SupportsFloat",
    "Generator", "KeysView", "ValuesView", "ItemsView",
}
ALIASES = {"List": "list", "Dict": "dict", "Set": "set", "FrozenSet": "frozenset", "Tuple": "tuple", "Type": "type"}
SELF_TV = TypeVarType("Self", SELF_ID, ANY)
_STUB_CACHE: dict[str, Module] = {}  # stub modules are never changed by checking, so programs share them


@dataclass(eq=False)
class Symbol:
    name: str
    kind: str  # class, func, var, module, typevar, special, alias
    type: Type = ANY
    node: ast.AST | None = None
    info: ClassInfo | None = None
    declared: bool = False  # has an annotation (or is a def/class)
    pending: bool = False  # return type still to be inferred
    target: str = ""  # module name or special name
    hm: bool = False  # signature inferred by the Hindley-Milner pass


@dataclass(eq=False)
class Module:
    name: str
    path: str
    source: str
    tree: ast.Module | None
    is_stub: bool = False
    symbols: dict[str, Symbol] = field(default_factory=dict)

    @cached_property
    def lines(self) -> list[str]:
        return self.source.splitlines()


class Scope:
    """Names visible to an annotation: type parameters first, then the module, then builtins."""

    def __init__(self, program: Program, module: Module, tvars: dict[str, TypeVarType] | None = None,
                 cls: ClassInfo | None = None, collect: list[TypeVarType] | None = None) -> None:
        self.program = program
        self.module = module
        self.tvars = tvars or {}
        self.cls = cls
        self.collect = collect  # free type variables of a function signature land here

    def lookup(self, name: str) -> Symbol | None:
        return self.program.lookup(self.module, name)


class Program:
    def __init__(self) -> None:
        self.modules: dict[str, Module] = {}
        self.sources: dict[str, Path] = {}
        self.diags: list[Diagnostic] = []
        self.analyzing: set[str] = set()
        self.builtins = self.load_stub("builtins")
        for m in list(self.modules.values()):
            if m.name in ("typing", "typing_extensions"):
                for n in ABC_NAMES:
                    m.symbols[n] = self.builtins.symbols[n]

    # ------------------------------------------------------------ modules

    def load_stub(self, name: str) -> Module:
        cached = _STUB_CACHE.get(name)
        if cached is not None:
            self.modules[name] = cached
            if name == "builtins":
                for sym in cached.symbols.values():
                    if sym.kind == "class" and sym.info is not None:
                        subtype.BUILTINS[sym.name] = sym.info
            for imported in ("typing",):
                self.get_module(imported)
            return cached
        mod = self._load_stub(name)
        _STUB_CACHE[name] = mod
        return mod

    def _load_stub(self, name: str) -> Module:
        path = STUB_DIR / f"{name}.pyi"
        src = path.read_text()
        mod = Module(name, f"<stub {name}>", src, ast.parse(src, f"{name}.pyi"), is_stub=True)
        self.modules[name] = mod
        self.analyze(mod)
        return mod

    def get_module(self, name: str) -> Module | None:
        if name in self.modules:
            return self.modules[name]
        if name in ("typing", "typing_extensions", "collections.abc", "dataclasses"):
            mod = Module(name, f"<{name}>", "", None, is_stub=True)
            self.modules[name] = mod
            names = (SPECIAL if name != "collections.abc" else set()) | (ABC_NAMES if name != "dataclasses" else set())
            if name == "dataclasses":
                names = {"dataclass", "field"}
            for n in names:
                if n not in ABC_NAMES:
                    mod.symbols[n] = Symbol(n, "special", target=n)
                elif "builtins" in self.modules and hasattr(self, "builtins"):
                    mod.symbols[n] = self.builtins.symbols[n]
            if name != "dataclasses":
                mod.symbols["Callable"] = Symbol("Callable", "special", target="Callable")
            return mod
        if (STUB_DIR / f"{name}.pyi").exists():
            return self.load_stub(name)
        if name in self.sources:
            return self.load_source(name, self.sources[name])
        return None

    def load_source(self, name: str, path: Path, display: str | None = None) -> Module:
        if name in self.modules:
            return self.modules[name]
        shown = display or str(path)
        try:
            src = importlib.util.decode_source(path.read_bytes())  # PEP 263 coding cookies and a UTF-8 BOM
        except (UnicodeDecodeError, SyntaxError, LookupError) as e:
            mod = Module(name, shown, "", None)
            self.modules[name] = mod
            self.diags.append(Diagnostic(shown, 1, 1, 1, 2, "error", "syntax", f"cannot decode the file: {e}"))
            return mod
        return self.load_text(name, src, shown)

    def load_text(self, name: str, src: str, shown: str) -> Module:
        try:
            tree = ast.parse(src, shown)
        except (SyntaxError, RecursionError, MemoryError) as e:
            mod = Module(name, shown, src, None)
            self.modules[name] = mod
            line, col = (e.lineno or 1, e.offset or 1) if isinstance(e, SyntaxError) else (1, 1)
            msg = e.msg if isinstance(e, SyntaxError) else "the file is nested too deeply to parse"
            self.diags.append(Diagnostic(shown, line, col, line, col + 1, "error", "syntax", f"invalid syntax: {msg}"))
            return mod
        mod = Module(name, shown, src, tree)
        self.modules[name] = mod
        self.analyze(mod)
        return mod

    def lookup(self, module: Module, name: str) -> Symbol | None:
        sym = module.symbols.get(name)
        if sym is None and module is not self.builtins:
            sym = self.builtins.symbols.get(name)
            if sym is not None and name.startswith("_"):
                return None
        return sym

    def error(self, module: Module, node: ast.AST, code: str, msg: str, suggestion: str | None = None) -> None:
        if module.is_stub:
            raise AssertionError(f"error in stub {module.name}: {msg} at line {getattr(node, 'lineno', '?')}")
        line, col, eline, ecol = span(module.lines, node)
        self.diags.append(Diagnostic(module.path, line, col, eline, ecol, "error", code, msg, suggestion))

    # ------------------------------------------------------------ analysis

    def analyze(self, mod: Module) -> None:
        assert mod.tree is not None
        body = mod.tree.body
        # Pass 1: names of classes, functions and type variables, then imports. Declaring the module's own
        # names first lets two modules import from each other: each sees the other's (still empty) symbols.
        imports = [s for s in body if isinstance(s, ast.Import | ast.ImportFrom) or
                   (isinstance(s, ast.If) and _is_type_checking(s.test))]
        for stmt in body:
            if stmt not in imports:
                self._declare(mod, stmt)
        for stmt in imports:
            before = dict(mod.symbols)
            self._declare(mod, stmt)
            for k, old in before.items():  # a later definition of the same name wins over the import
                if mod.symbols.get(k) is not old and getattr(old.node, "lineno", 0) > stmt.lineno:
                    mod.symbols[k] = old
        if mod.name == "builtins":
            for sym in mod.symbols.values():
                if sym.kind == "class" and sym.info is not None:
                    subtype.BUILTINS[sym.name] = sym.info
        # Pass 2: type variables, class headers (bases first), then aliases.
        for stmt in body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                self._alias_or_typevar(mod, stmt)
        classes = [s for s in body if isinstance(s, ast.ClassDef)]
        done: set[str] = set()
        while classes:
            local = {c.name for c in classes}
            ready = [c for c in classes if not ({n.id for b in c.bases for n in ast.walk(b) if isinstance(n, ast.Name)}
                                                 & (local - {c.name}))]
            if not ready:
                ready = classes[:1]
            for c in ready:
                self._class_header(mod, c)
                done.add(c.name)
            classes = [c for c in classes if c.name not in done]
        for stmt in body:
            if isinstance(stmt, ast.TypeAlias) or (isinstance(stmt, ast.Assign) and not isinstance(stmt.value, ast.Call)):
                self._alias_or_typevar(mod, stmt)
        # Pass 3: members and signatures.
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                self._class_body(mod, stmt)
        funcs: dict[str, list[FuncDef]] = {}
        for stmt in body:
            if isinstance(stmt, FuncDef):
                funcs.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                t = self.annotation(stmt.annotation, Scope(self, mod))
                mod.symbols[stmt.target.id] = Symbol(stmt.target.id, "var", t, stmt, declared=True)
        for name, defs in funcs.items():
            sym = mod.symbols[name]
            sym.type, sym.pending = self.function_group(defs, Scope(self, mod), None)

    def _declare(self, mod: Module, stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.ClassDef):
            info = ClassInfo(stmt.name, mod.name, node=stmt)
            mod.symbols[stmt.name] = Symbol(stmt.name, "class", TypeType(Instance(info)), stmt, info, True)
        elif isinstance(stmt, FuncDef):
            mod.symbols[stmt.name] = Symbol(stmt.name, "func", ANY, stmt, declared=True)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                target = alias.name if alias.asname else alias.name.split(".")[0]
                m = self.get_module(alias.name)
                if m is None:
                    self.error(mod, stmt, "import-not-found", f'Cannot find module "{alias.name}"')
                    mod.symbols[alias.asname or target] = Symbol(target, "var", ANY, stmt)
                else:
                    mod.symbols[alias.asname or target] = Symbol(target, "module", ModuleType(alias.name), stmt,
                                                                 target=alias.name)
        elif isinstance(stmt, ast.ImportFrom):
            m = self.get_module(stmt.module or "") if stmt.level == 0 else None
            for alias in stmt.names:
                local = alias.asname or alias.name
                if m is None:
                    if alias is stmt.names[0]:
                        self.error(mod, stmt, "import-not-found", f'Cannot find module "{stmt.module}"')
                    mod.symbols[local] = Symbol(local, "var", ANY, stmt)
                    continue
                sym = m.symbols.get(alias.name)
                if sym is None:
                    self.error(mod, stmt, "attr-defined", f'Module "{m.name}" has no attribute "{alias.name}"')
                    mod.symbols[local] = Symbol(local, "var", ANY, stmt)
                else:
                    mod.symbols[local] = sym
        elif isinstance(stmt, ast.If) and _is_type_checking(stmt.test):
            for s in stmt.body:
                self._declare(mod, s)

    def _alias_or_typevar(self, mod: Module, stmt: ast.Assign | ast.TypeAlias) -> None:
        if isinstance(stmt, ast.TypeAlias):
            tvars = {p.name: self._type_param(mod, p) for p in stmt.type_params if isinstance(p, ast.TypeVar)}
            t = self.annotation(stmt.value, Scope(self, mod, tvars))
            mod.symbols[stmt.name.id] = Symbol(stmt.name.id, "alias", t, stmt, declared=True)
            return
        if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
            return
        name = stmt.targets[0].id
        v = stmt.value
        if isinstance(v, ast.Call) and self._special_name(mod, v.func) == "TypeVar":
            mod.symbols[name] = Symbol(name, "typevar", self._typevar_call(mod, v, name), stmt, declared=True)
        elif isinstance(v, ast.Subscript | ast.BinOp | ast.Name | ast.Attribute) and _looks_like_type(v):
            errs = len(self.diags)
            try:
                t = self.annotation(v, Scope(self, mod), quiet=True)
            except _NotAType:
                del self.diags[errs:]
                return
            mod.symbols[name] = Symbol(name, "alias", t, stmt, declared=True)

    def _special_name(self, mod: Module, e: ast.expr) -> str | None:
        if isinstance(e, ast.Name):
            sym = self.lookup(mod, e.id)
        elif isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name):
            msym = self.lookup(mod, e.value.id)
            if msym is None or msym.kind != "module":
                return None
            m = self.get_module(msym.target)
            sym = m.symbols.get(e.attr) if m else None
        else:
            return None
        return sym.target if sym is not None and sym.kind == "special" else None

    def _typevar_call(self, mod: Module, v: ast.Call, name: str) -> TypeVarType:
        scope = Scope(self, mod)
        values = tuple(self.annotation(a, scope) for a in v.args[1:])
        bound: Type = named("object")
        variance = Variance.INVARIANT
        for kw in v.keywords:
            if kw.arg == "bound":
                bound = self.annotation(kw.value, scope)
            elif kw.arg == "covariant" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                variance = Variance.COVARIANT
            elif kw.arg == "contravariant" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                variance = Variance.CONTRAVARIANT
        return TypeVarType(name, fresh_id(), bound, values, variance)

    def _type_param(self, mod: Module, p: ast.TypeVar) -> TypeVarType:
        scope = Scope(self, mod)
        bound: Type = named("object")
        values: tuple[Type, ...] = ()
        if isinstance(p.bound, ast.Tuple):
            values = tuple(self.annotation(e, scope) for e in p.bound.elts)
        elif p.bound is not None:
            bound = self.annotation(p.bound, scope)
        return TypeVarType(p.name, fresh_id(), bound, values)

    def _class_header(self, mod: Module, node: ast.ClassDef) -> None:
        sym = mod.symbols[node.name]
        info = sym.info
        assert info is not None
        tvars: dict[str, TypeVarType] = {}
        for p in node.type_params:
            if isinstance(p, ast.TypeVar):
                tvars[p.name] = self._type_param(mod, p)
        declared: list[TypeVarType] | None = list(tvars.values()) if tvars else None
        found: list[TypeVarType] = []
        scope = Scope(self, mod, tvars, collect=found)
        for b in node.bases:
            base = b.value if isinstance(b, ast.Subscript) else b
            special = self._special_name(mod, base)
            if special in ("Generic", "Protocol"):
                if special == "Protocol":
                    info.is_protocol = True
                if isinstance(b, ast.Subscript):
                    elts = b.slice.elts if isinstance(b.slice, ast.Tuple) else [b.slice]
                    vs = [self.annotation(e, scope) for e in elts]
                    if special == "Generic" or declared is None:
                        declared = [v for v in vs if isinstance(v, TypeVarType)]
                continue
            if special == "TypedDict":
                info.typeddict = {}
                continue
            bsym = self._resolve(b, scope)
            if bsym is not None and bsym.kind == "class" and bsym.info is not None and bsym.info.typeddict is not None:
                info.typeddict = {}
                info.bases.append(Instance(bsym.info))
                continue
            t = self.annotation(b, scope)
            if isinstance(t, Instance):
                info.bases.append(t)
            elif isinstance(t, TupleType):
                info.bases.append(subtype.tuple_fallback(t))
            elif t is not ANY:
                self.error(mod, b, "misc", "Invalid base class")
        if info.typeddict is None and any(b.info.typeddict is not None for b in info.bases):
            info.typeddict = {}
        if not info.bases and not (info.name == "object" and mod.name == "builtins"):
            info.bases.append(named("object"))
        info.type_vars = declared if declared is not None else _dedupe(found)

    def _class_body(self, mod: Module, node: ast.ClassDef) -> None:
        sym = mod.symbols[node.name]
        info = sym.info
        assert info is not None
        tvars = {v.name: v for v in info.type_vars}
        scope = Scope(self, mod, tvars, info)
        groups: dict[str, list[FuncDef]] = {}
        for stmt in node.body:
            if isinstance(stmt, FuncDef):
                groups.setdefault(stmt.name, []).append(stmt)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                t = self.annotation(stmt.annotation, scope)
                if info.typeddict is not None:
                    info.typeddict[stmt.target.id] = t
                else:
                    info.members[stmt.target.id] = Member(stmt.target.id, t, "attr", stmt)
            elif isinstance(stmt, ast.Assign) and info.typeddict is None:
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        info.members[tgt.id] = Member(tgt.id, _constant_type(stmt.value), "attr", stmt)
        for name, defs in groups.items():
            first = defs[0]
            kind = "method"
            for d in first.decorator_list:
                dn = d.id if isinstance(d, ast.Name) else d.attr if isinstance(d, ast.Attribute) else ""
                if dn in ("staticmethod", "classmethod", "property"):
                    kind = dn
            settable = True
            if kind == "property":
                # the getter carries the type; ``@name.setter`` only makes the property writable
                settable = any(isinstance(d, ast.Attribute) and d.attr == "setter" for f in defs[1:] for d in f.decorator_list)
                t, pending = self.signature(first, scope, info)
            else:
                t, pending = self.function_group(defs, scope, info)
            info.members[name] = Member(name, t, kind, first, pending, settable)
            # attributes declared through self in method bodies
            for fdef in defs:
                self._self_attributes(mod, fdef, info, scope)
        if info.typeddict is not None:
            for b in info.bases:
                if b.info.typeddict:
                    for k, v in b.info.typeddict.items():
                        info.typeddict.setdefault(k, v)
        if any(_decorator_name(d) == "dataclass" for d in node.decorator_list):
            self._dataclass_init(mod, node, info)

    def _dataclass_init(self, mod: Module, node: ast.ClassDef, info: ClassInfo) -> None:
        """Fields come from dataclass bases first (most basic first), then this class; a redefinition keeps its place."""
        fields: dict[str, tuple[Type, bool]] = {}
        kw_only = any(isinstance(d, ast.Call) and _decorator_name(d) == "dataclass" and any(
            k.arg == "kw_only" and isinstance(k.value, ast.Constant) and k.value.value is True for k in d.keywords)
            for d in node.decorator_list)
        me = Instance(info, tuple(info.type_vars))
        for base in reversed(info.mro()[1:]):
            if base.dataclass_fields is None:
                continue
            mapped = subtype.map_to_supertype(me, base)
            env = subtype.env_of(mapped) if mapped is not None else {}
            for name, t, has_default in base.dataclass_fields:
                fields[name] = (substitute(t, env), has_default)
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                if self._special_name(mod, stmt.annotation.value if isinstance(stmt.annotation, ast.Subscript)
                                      else stmt.annotation) == "ClassVar":
                    continue
                name = stmt.target.id
                v = stmt.value
                has_default = v is not None and not (isinstance(v, ast.Call) and _decorator_name(v) == "field" and not any(
                    k.arg in ("default", "default_factory") for k in v.keywords))
                fields[name] = (info.members[name].type, has_default)
                before = list(fields)[:list(fields).index(name)]
                if not kw_only and not has_default and any(fields[n][1] for n in before):
                    self.error(mod, stmt, "misc", "Attributes without a default cannot follow attributes with one")
        info.dataclass_fields = [(n, t, d) for n, (t, d) in fields.items()]
        if any(isinstance(d, ast.Call) and _decorator_name(d) == "dataclass" and any(
                k.arg == "frozen" and isinstance(k.value, ast.Constant) and k.value.value is True for k in d.keywords)
               for d in node.decorator_list):
            for n in fields:
                if n in info.members:
                    info.members[n].settable = False  # assigning raises FrozenInstanceError
        if "__init__" in info.members:
            return
        kinds = (Kind.KW_OPT, Kind.KW) if kw_only else (Kind.OPT, Kind.POS)
        params = [Param("self", ANY)] + [Param(n, t, kinds[0] if d else kinds[1]) for n, (t, d) in fields.items()]
        info.members["__init__"] = Member("__init__", CallableType(tuple(params), named("NoneType"), name="__init__"),
                                          "method", node)

    def _self_attributes(self, mod: Module, fn: FuncDef, info: ClassInfo, scope: Scope) -> None:
        if not fn.args.args:
            return
        me = fn.args.args[0].arg
        for stmt in ast.walk(fn):
            if isinstance(stmt, ast.AnnAssign) and _is_self_attr(stmt.target, me):
                assert isinstance(stmt.target, ast.Attribute)
                tv = dict(scope.tvars)
                t = self.annotation(stmt.annotation, Scope(self, mod, tv, info))
                info.members[stmt.target.attr] = Member(stmt.target.attr, t, "attr", stmt)
            elif isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    if _is_self_attr(tgt, me):
                        assert isinstance(tgt, ast.Attribute)
                        if info.lookup(tgt.attr) is None and tgt.attr not in info.members:
                            info.members[tgt.attr] = Member(tgt.attr, ANY, "attr", fn, pending=True)

    # ------------------------------------------------------------ functions

    def function_group(self, defs: list[FuncDef], scope: Scope, cls: ClassInfo | None) -> tuple[Type, bool]:
        overloads = [d for d in defs if any(_decorator_name(x) == "overload" for x in d.decorator_list)]
        if overloads:
            items = tuple(self.signature(d, scope, cls)[0] for d in overloads)
            return (Overloaded(items) if len(items) > 1 else items[0]), False
        return self.signature(defs[-1], scope, cls)

    def signature(self, fn: FuncDef, scope: Scope, cls: ClassInfo | None, body: bool = False) -> tuple[CallableType, bool]:
        """The declared signature, and whether the return type still has to be inferred.

        Calling an ``async def`` gives a coroutine, which this subset does not model: callers see ``Any``
        as the result, while its body (``body=True``) is checked against the declared return type."""
        tvars = dict(scope.tvars)
        own: list[TypeVarType] = []
        for p in fn.type_params:
            if isinstance(p, ast.TypeVar):
                tv = self._type_param(scope.module, p)
                tvars[p.name] = tv
                own.append(tv)
        collect: list[TypeVarType] = []
        sc = Scope(self, scope.module, tvars, cls, collect)
        a = fn.args
        is_static = any(_decorator_name(d) == "staticmethod" for d in fn.decorator_list)
        is_class = any(_decorator_name(d) == "classmethod" for d in fn.decorator_list)
        params: list[Param] = []
        positional = a.posonlyargs + a.args
        defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
        for i, (arg, default) in enumerate(zip(positional, defaults, strict=True)):
            if i == 0 and cls is not None and not is_static and arg.annotation is None:
                self_t: Type = Instance(cls, tuple(cls.type_vars))
                t = TypeType(self_t) if is_class else self_t
            elif arg.annotation is not None:
                t = self.annotation(arg.annotation, sc)
            else:
                t = ANY
            kind = Kind.OPT if default is not None else Kind.POS
            params.append(Param(arg.arg, t, kind, i < len(a.posonlyargs) or arg.arg.startswith("__")))
        if a.vararg is not None:
            t = self.annotation(a.vararg.annotation, sc) if a.vararg.annotation else ANY
            params.append(Param(a.vararg.arg, t, Kind.STAR))
        for arg, kd in zip(a.kwonlyargs, a.kw_defaults, strict=True):
            t = self.annotation(arg.annotation, sc) if arg.annotation else ANY
            params.append(Param(arg.arg, t, Kind.KW_OPT if kd is not None else Kind.KW))
        if a.kwarg is not None:
            t = self.annotation(a.kwarg.annotation, sc) if a.kwarg.annotation else ANY
            params.append(Param(a.kwarg.arg, t, Kind.STAR2))
        pending = False
        if fn.returns is not None:
            ret = self.annotation(fn.returns, sc)
        elif fn.name == "__init__" or scope.module.is_stub:
            ret = named("NoneType")
        else:
            ret, pending = ANY, True
        free = _dedupe(own + collect)
        if isinstance(fn, ast.AsyncFunctionDef) and not body:
            ret, pending = ANY, False
        return CallableType(tuple(params), ret, tuple(free), fn.name), pending

    # ------------------------------------------------------------ annotations

    def annotation(self, e: ast.expr | None, scope: Scope, quiet: bool = False) -> Type:
        if e is None:
            return ANY
        try:
            return self._ann(e, scope)
        except _NotAType as bad:
            if quiet:
                raise
            if not scope.module.is_stub:
                self.error(scope.module, bad.node or e, "valid-type", bad.msg)
                return ANY
            raise AssertionError(bad.msg) from None

    def _resolve(self, e: ast.expr, scope: Scope) -> Symbol | None:
        if isinstance(e, ast.Name):
            return scope.lookup(e.id)
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name | ast.Attribute):
            base = self._resolve(e.value, scope)
            if base is not None and base.kind == "module":
                m = self.get_module(base.target)
                return m.symbols.get(e.attr) if m else None
        return None

    def _ann(self, e: ast.expr, scope: Scope) -> Type:
        if isinstance(e, ast.Constant):
            if e.value is None:
                return named("NoneType")
            if isinstance(e.value, str):
                try:
                    inner = ast.parse(e.value, mode="eval").body
                except SyntaxError:
                    raise _NotAType(f'Invalid forward reference "{e.value}"', e) from None
                ast.copy_location(inner, e)
                for n in ast.walk(inner):
                    ast.copy_location(n, e)
                return self._ann(inner, scope)
            raise _NotAType("Invalid type: a literal value is not a type (use Literal[...])", e)
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):
            return make_union([self._ann(e.left, scope), self._ann(e.right, scope)])
        if isinstance(e, ast.Name) and e.id in scope.tvars:
            return scope.tvars[e.id]
        if isinstance(e, ast.Name | ast.Attribute):
            sym = self._resolve(e, scope)
            if sym is None:
                name = e.id if isinstance(e, ast.Name) else e.attr
                raise _NotAType(f'Name "{name}" is not defined', e)
            return self._sym_type(sym, e, scope, [])
        if isinstance(e, ast.Subscript):
            sym = self._resolve(e.value, scope)
            if sym is None:
                raise _NotAType("Invalid type: subscripted value is not a known class", e)
            elts = list(e.slice.elts) if isinstance(e.slice, ast.Tuple) else [e.slice]
            if sym.kind == "special":
                return self._special(sym.target, elts, e, scope)
            return self._sym_type(sym, e, scope, elts)
        if isinstance(e, ast.List | ast.Tuple):
            raise _NotAType("Bracketed expression is not valid as a type", e)
        raise _NotAType("Invalid type expression", e)

    def _sym_type(self, sym: Symbol, e: ast.expr, scope: Scope, elts: list[ast.expr]) -> Type:
        if sym.kind == "special":
            if sym.target in ALIASES:
                return self._sym_type(self.builtins.symbols[ALIASES[sym.target]], e, scope, elts)
            return self._special(sym.target, None, e, scope)
        if sym.kind == "typevar":
            tv = sym.type
            assert isinstance(tv, TypeVarType)
            bound_by_class = scope.cls is not None and any(v.id == tv.id for v in scope.cls.type_vars)
            if scope.collect is not None and not bound_by_class:
                scope.collect.append(tv)
            return tv
        if sym.kind == "alias":
            return sym.type
        if sym.kind == "class":
            info = sym.info
            assert info is not None
            if info.typeddict is not None:
                return typeddict_type(info)
            if info.name == "tuple" and info.module == "builtins":
                if not elts:
                    return TupleType((), ANY)
                if len(elts) == 2 and isinstance(elts[1], ast.Constant) and elts[1].value is Ellipsis:
                    return TupleType((), self._ann(elts[0], scope))
                if len(elts) == 1 and isinstance(elts[0], ast.Tuple) and not elts[0].elts:
                    return TupleType(())
                return TupleType(tuple(self._ann(x, scope) for x in elts))
            if info.name == "type" and info.module == "builtins" and elts:
                return TypeType(self._ann(elts[0], scope))
            if info.name == "NoneType" and info.module == "builtins":
                return named("NoneType")
            if not elts:
                return Instance(info, tuple(ANY for _ in info.type_vars))
            if len(elts) != len(info.type_vars):
                raise _NotAType(f'"{info.name}" expects {len(info.type_vars)} type arguments, but {len(elts)} given', e)
            args = tuple(self._ann(x, scope) for x in elts)
            for v, a, x in zip(info.type_vars, args, elts, strict=True):
                if v.values and not isinstance(a, TypeVarType) and not any(subtype.is_equivalent(a, c) for c in v.values):
                    self.error(scope.module, x, "type-var", f'Value of type variable "{v.name}" of "{info.name}" cannot be "{a}"')
                elif not v.values and not subtype.is_subtype(a, v.upper_bound):
                    self.error(scope.module, x, "type-var",
                               f'Type argument "{a}" of "{info.name}" must be a subtype of "{v.upper_bound}"')
            return Instance(info, args)
        if sym.kind == "module":
            raise _NotAType(f'Module "{sym.target}" is not valid as a type', e)
        raise _NotAType(f'Variable "{sym.name}" is not valid as a type', e)

    def _special(self, name: str, elts: list[ast.expr] | None, e: ast.expr, scope: Scope) -> Type:
        if name in ALIASES:
            return self._sym_type(self.builtins.symbols[ALIASES[name]], e, scope, elts or [])
        if elts is None:
            if name == "Any":
                return ANY
            if name in ("Never", "NoReturn"):
                return NEVER
            if name == "Self":
                return SELF_TV
            if name == "Callable":
                return CallableType((), ANY, any_params=True)
            if name in ("Final", "ClassVar"):
                return ANY
            if name in ("Optional", "Union", "Literal"):
                raise _NotAType(f'"{name}" needs type arguments', e)
            raise _NotAType(f'"{name}" is not valid as a type', e)
        if name == "Optional":
            return make_union([self._ann(elts[0], scope), named("NoneType")])
        if name == "Union":
            return make_union([self._ann(x, scope) for x in elts])
        if name in ("Final", "ClassVar"):
            return self._ann(elts[0], scope)
        if name == "Literal":
            out: list[Type] = []
            for x in elts:
                if isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.USub) and isinstance(x.operand, ast.Constant) \
                        and type(x.operand.value) is int:
                    out.append(LiteralType(-x.operand.value, named("int")))
                elif isinstance(x, ast.Constant) and x.value is None:
                    out.append(named("NoneType"))
                elif isinstance(x, ast.Constant) and isinstance(x.value, int | str | bytes):
                    fb = {int: "int", str: "str", bool: "bool", bytes: "bytes"}[type(x.value)]
                    out.append(LiteralType(x.value, named(fb)))
                else:
                    raise _NotAType("Invalid Literal parameter: only int, str, bytes, bool and None are allowed", x)
            return make_union(out)
        if name == "Callable":
            if len(elts) != 2:
                raise _NotAType('Callable must be used as "Callable[[arg, ...], result]"', e)
            ret = self._ann(elts[1], scope)
            if isinstance(elts[0], ast.Constant) and elts[0].value is Ellipsis:
                return CallableType((), ret, any_params=True)
            if not isinstance(elts[0], ast.List):
                raise _NotAType('The first argument to Callable must be a list of types or "..."', elts[0])
            return CallableType(tuple(Param(None, self._ann(x, scope), Kind.POS, True) for x in elts[0].elts), ret)
        raise _NotAType(f'"{name}" is not valid as a type', e)


class _NotAType(Exception):
    def __init__(self, msg: str, node: ast.AST | None = None) -> None:
        super().__init__(msg)
        self.msg = msg
        self.node = node


def _dedupe(vs: list[TypeVarType]) -> list[TypeVarType]:
    out: list[TypeVarType] = []
    for v in vs:
        if all(v.id != o.id for o in out) and v.id != SELF_ID:
            out.append(v)
    return out


def _decorator_name(d: ast.expr) -> str:
    if isinstance(d, ast.Call):
        d = d.func
    if isinstance(d, ast.Name):
        return d.id
    if isinstance(d, ast.Attribute):
        return d.attr
    return ""


def _is_self_attr(t: ast.expr, me: str) -> bool:
    return isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == me


def _is_type_checking(e: ast.expr) -> bool:
    return (isinstance(e, ast.Name) and e.id == "TYPE_CHECKING") or (isinstance(e, ast.Attribute) and e.attr == "TYPE_CHECKING")


def _looks_like_type(v: ast.expr) -> bool:
    if isinstance(v, ast.Name):
        return v.id[:1].isupper() or v.id in ("int", "str", "float", "bool", "bytes", "complex", "object")
    if isinstance(v, ast.BinOp):
        return isinstance(v.op, ast.BitOr) and _looks_like_type(v.left) and (
            _looks_like_type(v.right) or (isinstance(v.right, ast.Constant) and v.right.value is None))
    if isinstance(v, ast.Subscript):
        return _looks_like_type(v.value) or (isinstance(v.value, ast.Name) and v.value.id in ("list", "dict", "set", "tuple", "type"))
    if isinstance(v, ast.Attribute):
        return v.attr[:1].isupper()
    return False


def _constant_type(e: ast.expr) -> Type:
    if isinstance(e, ast.Constant):
        v = e.value
        if v is None:
            return named("NoneType")
        for py, nm in ((bool, "bool"), (int, "int"), (float, "float"), (str, "str"), (bytes, "bytes")):
            if type(v) is py:
                return named(nm)
    return ANY


def typeddict_type(info: ClassInfo) -> TypedDictType:
    assert info.typeddict is not None
    return TypedDictType(info.name, tuple(info.typeddict.items()), named("Mapping", named("str"), named("object")))
