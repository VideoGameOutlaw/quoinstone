from typing import Literal

Mode = Literal["r", "w", "a"]


def open_mode(m: Mode) -> int:
    if m == "r":
        reveal_type(m)  # R: Literal['r']
        return 0
    reveal_type(m)  # R: Literal['w', 'a']
    if m != "w":
        reveal_type(m)  # R: Literal['a']
    return 1


def truthy_bool(b: bool) -> None:
    if b:
        reveal_type(b)  # R: Literal[True]
    else:
        reveal_type(b)  # R: Literal[False]


def falsy_list(xs: list[int] | None) -> int:
    if xs:
        return len(xs)
    reveal_type(xs)  # R: list[int] | None
    return 0


def ternary(x: str | None) -> None:
    y = x.upper() if x else "none"
    reveal_type(y)  # R: str
