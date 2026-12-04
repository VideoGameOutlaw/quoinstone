from typing import Optional


def a(x: Optional[int]) -> int:
    if x is None:
        reveal_type(x)  # R: None
        return 0
    reveal_type(x)  # R: int
    return x


def b(x: int | None) -> int:
    if x is not None:
        return x + 1
    return x  # E: return-value


def c(x: int | None) -> int:
    return x + 1  # E: operator


def d(s: str | None) -> str:
    return s.upper()  # E: union-attr


def e(x: int | None) -> int:
    if not x:
        reveal_type(x)  # R: int | None
        return 0
    reveal_type(x)  # R: int
    return x


def f(x: int | None, y: int | None) -> int:
    if x is not None and y is not None:
        return x + y
    if x is None or y is None:
        return 0
    return 1


def g(x: str | None) -> str:
    return x if x is not None else ""


def h(x: str | None) -> str:
    return x or ""


def i(x: str | None) -> str:
    assert x is not None
    return x


def j(x: int | None) -> None:
    while x is not None:
        reveal_type(x)  # R: int
        x = None
    reveal_type(x)  # R: None
