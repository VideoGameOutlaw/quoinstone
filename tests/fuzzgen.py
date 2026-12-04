"""A typed generator of random well-typed programs, with marked sites for ill-typed mutants.

Every expression is generated *for* a type, so the program is well typed by construction.
Sites where the context fixes the type (annotated assignments, arguments, returns) are
wrapped in markers; ``mutant(i)`` replaces site ``i`` with a value of an incompatible type.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

INT, FLOAT, STR, BOOL = "int", "float", "str", "bool"
LINT, OINT, OSTR, UIS, TIS = "list[int]", "int | None", "str | None", "int | str", "tuple[int, str]"
DSI, PROTO = "dict[str, int]", "Sized2"
TYPES = [INT, FLOAT, STR, BOOL, LINT, OINT, OSTR, UIS, TIS, DSI]
WRONG = {INT: '"oops"', FLOAT: '"oops"', STR: "42", BOOL: '"oops"', LINT: "7", OINT: '"oops"', OSTR: "3.5",
         UIS: "2.5", TIS: "(1, 2)", DSI: "[1]", PROTO: '"text"'}
OPEN, CLOSE = "\x01", "\x02"

# Every program starts with these: a generic function, a protocol with a nominal class hierarchy that
# implements it structurally, and a higher-order function. The generator calls them with typed arguments.
PRELUDE = """from typing import Callable, Protocol


class Sized2(Protocol):
    def size(self) -> int: ...


class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def size(self) -> int:
        return self.n


class Pair(Box):
    def size(self) -> int:
        return self.n * 2


def first[T](xs: list[T]) -> T:
    return xs[0]


def measure(s: Sized2) -> int:
    return s.size()


def apply_twice(f: Callable[[int], int], x: int) -> int:
    return f(f(x))


"""


def fits(have: str, want: str) -> bool:
    if have == want:
        return True
    return (have, want) in {(BOOL, INT), (INT, FLOAT), (BOOL, FLOAT), (INT, OINT), (BOOL, OINT), (STR, OSTR),
                            (INT, UIS), (STR, UIS), (BOOL, UIS)}


@dataclass
class Func:
    name: str
    params: list[tuple[str, str]]
    ret: str


@dataclass
class Gen:
    rng: random.Random
    funcs: list[Func] = field(default_factory=list)
    sites: int = 0
    counter: int = 0

    def fresh(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def site(self, text: str, ty: str) -> str:
        self.sites += 1
        return f"{OPEN}{ty}{OPEN}{text}{CLOSE}"

    def pick(self, env: dict[str, str], ty: str) -> str | None:
        names = [n for n, t in env.items() if fits(t, ty)]
        return self.rng.choice(names) if names else None

    def expr(self, ty: str, env: dict[str, str], depth: int = 0) -> str:
        r = self.rng.random()
        var = self.pick(env, ty)
        if var is not None and (r < 0.35 or depth > 2):
            return var
        if depth > 2:
            return self.leaf(ty)
        calls = [f for f in self.funcs if fits(f.ret, ty)]
        if calls and r < 0.5:
            f = self.rng.choice(calls)
            args = ", ".join(self.site(self.expr(t, env, depth + 1), t) for _, t in f.params)
            return f"{f.name}({args})"
        d = depth + 1
        e = lambda t: self.expr(t, env, d)  # noqa: E731
        options: dict[str, list] = {
            INT: [lambda: f"({e(INT)} + {e(INT)})", lambda: f"({e(INT)} * {e(INT)} % 1000)", lambda: f"len({e(LINT)})",
                  lambda: f"abs({e(INT)})", lambda: f"({e(INT)} if {e(BOOL)} else {e(INT)})",
                  lambda: self.unwrap_opt(env, INT, d), lambda: f"{e(TIS)}[0]", lambda: f"int({e(FLOAT)} % 1000)",
                  lambda: f"max({e(INT)}, {e(INT)})", lambda: f"len({e(STR)})", lambda: self.leaf(INT),
                  lambda: f"first([{e(INT)}, {e(INT)}])", lambda: f"measure({self.site(self.sized(env, d), PROTO)})",
                  lambda: f"apply_twice(lambda q: q + {self.leaf(INT)}, {e(INT)})", lambda: f'{e(DSI)}.get("k", 0)',
                  lambda: f"len({e(DSI)})"],
            FLOAT: [lambda: f"({e(FLOAT)} + {e(INT)})", lambda: f"({e(FLOAT)} / 2.0)", lambda: e(INT), lambda: self.leaf(FLOAT)],
            STR: [lambda: f"({e(STR)} + {e(STR)})", lambda: f"str({e(INT)})", lambda: f"{e(STR)}.upper()",
                  lambda: f'", ".join([{e(STR)}, {e(STR)}])', lambda: f"{e(TIS)}[1]", lambda: self.unwrap_opt(env, STR, d),
                  lambda: self.leaf(STR), lambda: f"first([{e(STR)}, {e(STR)}])"],
            BOOL: [lambda: f"({e(INT)} < {e(INT)})", lambda: f"({e(STR)} == {e(STR)})", lambda: f"(not {e(BOOL)})",
                   lambda: f"{e(STR)}.startswith({self.leaf(STR)})", lambda: self.isinstance_test(env), lambda: self.leaf(BOOL)],
            LINT: [lambda: f"[{e(INT)} + 0, {e(INT)} + 0]", lambda: f"sorted({e(LINT)})", lambda: f"[v + 1 for v in {e(LINT)}]",
                   lambda: f"{e(LINT)}[:2]", lambda: "[]"],
            OINT: [lambda: "None", lambda: e(INT), lambda: f"({e(INT)} if {e(BOOL)} else None)"],
            OSTR: [lambda: "None", lambda: e(STR)],
            UIS: [lambda: e(INT), lambda: e(STR), lambda: f"({e(INT)} if {e(BOOL)} else {e(STR)})"],
            TIS: [lambda: f"({e(INT)}, {e(STR)})"],
            DSI: [lambda: f'{{"k": {e(INT)}}}', lambda: f'{{{e(STR)}: {e(INT)}, "k": {e(INT)}}}'],
        }
        return self.rng.choice(options[ty])()

    def sized(self, env: dict[str, str], depth: int) -> str:
        return f"{self.rng.choice(['Box', 'Pair'])}({self.expr(INT, env, depth)})"

    def isinstance_test(self, env: dict[str, str]) -> str:
        # Only a variable declared int | str keeps both outcomes possible (they are never reassigned).
        us = [k for k, t in env.items() if t == UIS]
        return f"isinstance({self.rng.choice(us)}, int)" if us else self.leaf(BOOL)

    def unwrap_opt(self, env: dict[str, str], ty: str, depth: int) -> str:
        opt = self.pick(env, OINT if ty == INT else OSTR)
        if opt is None or env[opt] != (OINT if ty == INT else OSTR):
            return self.leaf(ty)
        return f"({opt} if {opt} is not None else {self.expr(ty, env, depth)})"

    def leaf(self, ty: str) -> str:
        r = self.rng
        return {INT: lambda: str(r.randint(0, 9)), FLOAT: lambda: f"{r.randint(0, 9)}.5",
                STR: lambda: r.choice(['"a"', '"bc"', '""', '"xyz"']), BOOL: lambda: r.choice(["(len(\"ab\") > 1)", "(len(\"\") > 0)"]),
                LINT: lambda: "[1, 2]", OINT: lambda: "None", OSTR: lambda: '"s"', UIS: lambda: "1", TIS: lambda: '(1, "t")',
                DSI: lambda: '{"k": 1}'}[ty]()

    def block(self, env: dict[str, str], indent: str, n: int, depth: int = 0) -> list[str]:
        out: list[str] = []
        for _ in range(n):
            r = self.rng.random()
            if r < 0.4 or depth > 1:
                ty = self.rng.choice(TYPES)
                name = self.fresh("v")
                out.append(f"{indent}{name}: {ty} = {self.site(self.expr(ty, env), ty)}")
                env[name] = ty
            elif r < 0.55:
                mut = [k for k, t in env.items() if not k.startswith("p") and t != UIS]
                if mut:
                    k = self.rng.choice(mut)
                    out.append(f"{indent}{k} = {self.site(self.expr(env[k], env), env[k])}")
            elif r < 0.7:
                out.append(f"{indent}if {self.expr(BOOL, env)}:")
                out += self.block(dict(env), indent + "    ", 2, depth + 1) or [f"{indent}    pass"]
                out.append(f"{indent}else:")
                out += self.block(dict(env), indent + "    ", 1, depth + 1) or [f"{indent}    pass"]
            elif r < 0.8:
                lst, acc = self.fresh("xs"), self.fresh("acc")
                out.append(f"{indent}{lst}: list[int] = {self.site(self.expr(LINT, env), LINT)}")
                out.append(f"{indent}{acc}: int = 0")
                out.append(f"{indent}for it in {lst}:")
                out.append(f"{indent}    {acc} = {acc} + it")
                env[lst], env[acc] = LINT, INT
            elif r < 0.85:
                # a loop whose condition narrows: n is an int inside the body and after the loop it may be None
                n = self.fresh("n")
                out.append(f"{indent}{n}: int | None = {self.site(self.expr(OINT, env), OINT)}")
                out.append(f"{indent}while {n} is not None and {n} < 5:")
                out.append(f"{indent}    {n} = {self.site(f'{n} + 1', OINT)}")
                env[n] = OINT
            elif r < 0.9:
                opts = [k for k, t in env.items() if t in (OINT, OSTR)]
                if opts:
                    o = self.rng.choice(opts)
                    base = INT if env[o] == OINT else STR
                    name = self.fresh("w")
                    out.append(f"{indent}if {o} is not None:")
                    out.append(f"{indent}    {name}: {base} = {self.site(f'{o} + {self.leaf(base)}', base)}")
            else:
                us = [k for k, t in env.items() if t == UIS]
                if us:
                    u = us[0]
                    name = self.fresh("w")
                    out.append(f"{indent}if isinstance({u}, int):")
                    out.append(f"{indent}    {name}: int = {self.site(f'{u} + 1', INT)}")
                    out.append(f"{indent}else:")
                    out.append(f"{indent}    {name}s: str = {self.site(f'{u}.upper()', STR)}")
        return out

    def function(self) -> list[str]:
        name = self.fresh("f")
        params = [(f"p{i}", self.rng.choice(TYPES)) for i in range(self.rng.randint(0, 3))]
        ret = self.rng.choice(TYPES)
        env = dict(params)
        sig = ", ".join(f"{p}: {t}" for p, t in params)
        lines = [f"def {name}({sig}) -> {ret}:"]
        for p, t in params:
            if t in (OINT, OSTR) and self.rng.random() < 0.5:
                # early return: the parameter is narrowed to its non-None part for the rest of the body
                lines.append(f"    if {p} is None:")
                lines.append(f"        return {self.site(self.expr(ret, env), ret)}")
                env[p] = INT if t == OINT else STR
        lines += self.block(env, "    ", self.rng.randint(1, 5))
        lines.append(f"    return {self.site(self.expr(ret, env), ret)}")
        self.funcs.append(Func(name, params, ret))
        return lines

    def program(self, n_funcs: int = 4) -> str:
        lines: list[str] = PRELUDE.splitlines()
        for _ in range(n_funcs):
            lines += self.function()
            lines.append("")
            lines.append("")
        env: dict[str, str] = {}
        lines.append("def main() -> None:")
        lines += self.block(env, "    ", 4)
        for f in self.funcs:
            args = ", ".join(self.site(self.expr(t, env), t) for _, t in f.params)
            lines.append(f"    {f.name}({args})")
        lines.append("")
        lines.append("")
        lines.append("main()")
        return "\n".join(lines) + "\n"


def strip(src: str) -> str:
    """The well-typed program: markers removed."""
    out = []
    i = 0
    while i < len(src):
        c = src[i]
        if c == OPEN:
            j = src.index(OPEN, i + 1)
            i = j + 1
            continue
        if c == CLOSE:
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def site_count(src: str) -> int:
    return src.count(CLOSE)


def site_codes(src: str, k: int) -> set[str]:
    """The error codes a mutant of site ``k`` must produce on its line: what the site's context checks."""
    start = [i for i, c in enumerate(src) if c == OPEN][0::2][k]
    before = strip(src[:start]).rsplit("\n", 1)[-1]
    if before.rstrip().endswith("return"):
        return {"return-value"}
    if re.search(r"(^|[^=!<>])=\s*$", before):
        return {"assignment"}
    return {"arg-type"}


def mutant(src: str, k: int) -> str:
    """Replace the k-th marked site (outermost order of opening) with an ill-typed value."""
    starts = [i for i, c in enumerate(src) if c == OPEN]
    opens = starts[0::2]  # each site opens with OPEN type OPEN
    start = opens[k]
    mid = src.index(OPEN, start + 1)
    ty = src[start + 1:mid]
    depth = 0
    j = mid + 1
    while True:
        if src[j] == OPEN:
            depth += 1
            j = src.index(OPEN, j + 1)
        elif src[j] == CLOSE:
            if depth == 0:
                break
            depth -= 1
        j += 1
    return strip(src[:start] + WRONG[ty] + src[j + 1:])


def generate(seed: int, n_funcs: int = 4) -> str:
    return Gen(random.Random(seed)).program(n_funcs)
