"""The state and hooks shared by the expression, display and narrowing rules."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .types import CallableType, ClassInfo, Type

if TYPE_CHECKING:
    from .driver import Context
    from .semanal import Module, Program, Symbol


def q(t: Type) -> str:
    return f'"{t}"'


@dataclass
class Arg:
    node: ast.expr | None
    type: Type | None = None
    name: str | None = None
    star: int = 0  # 1 for *args, 2 for **kwargs


class CheckerBase:
    quiet: int
    quiet_errors: int
    reporting: bool
    fresh_binding: bool
    state: dict[str, Type] | None
    declared: dict[str, Type]
    locals: set[str]
    yields: list[Type]
    ctx: Context
    prog: Program
    mod: Module
    sig: CallableType | None
    cls: ClassInfo | None
    ret_pending: bool

    def err(self, node: ast.AST, code: str, msg: str, suggestion: str | None = None) -> None:
        raise NotImplementedError

    def record(self, node: ast.AST, t: Type) -> None:
        raise NotImplementedError

    def error_count(self) -> int:
        raise NotImplementedError

    def name_type(self, e: ast.Name) -> Type:
        raise NotImplementedError

    def symbol_type(self, sym: Symbol) -> Type:
        raise NotImplementedError

    def special_call(self, e: ast.Call, expected: Type | None) -> Type | None:
        raise NotImplementedError

    def narrowed(self, state: dict[str, Type] | None, cond: ast.expr, positive: bool) -> dict[str, Type] | None:
        raise NotImplementedError

    def assign_name(self, target: ast.Name, t: Type, value: ast.AST | None) -> None:
        raise NotImplementedError

    def bind_target(self, target: ast.expr, t: Type, value: ast.AST | None = None) -> None:
        raise NotImplementedError

    def expr(self, e: ast.expr, expected: Type | None = None) -> Type:
        raise NotImplementedError

    def iter_elem(self, t: Type, node: ast.AST) -> Type:
        raise NotImplementedError

    def arg_type(self, a: Arg, ctx: Type | None) -> Type:
        raise NotImplementedError

    def call_callable(self, c: CallableType, args: list[Arg], node: ast.AST, expected: Type | None) -> tuple[Type, int]:
        raise NotImplementedError
