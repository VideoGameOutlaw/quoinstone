from typing import Any, overload


@overload
def parse(x: int) -> int: ...
@overload
def parse(x: str) -> str: ...
def parse(x: int | str) -> int | str:
    return x


def from_any(a: Any) -> None:
    reveal_type(parse(a))  # R: Any


def from_union(v: int | str) -> None:
    reveal_type(parse(v))  # R: int | str


def from_float(f: float) -> None:
    parse(f)  # E: call-overload


@overload
def pair(x: int, y: int) -> int: ...
@overload
def pair(x: str, y: int) -> str: ...
def pair(x: int | str, y: int) -> int | str:
    return x


def two(v: int | str, w: int | None) -> None:
    reveal_type(pair(v, 1))  # R: int | str
    pair(v, w)  # E: call-overload


m: str = max(1, 2)  # E: assignment
keys: list[int] = list({"a": 1}.keys())  # E: assignment
