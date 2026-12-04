from typing import Literal, NoReturn, assert_never


def fail(msg: str) -> NoReturn:
    raise RuntimeError(msg)


def use(x: int | None) -> int:
    if x is None:
        fail("none")
    return x


def exhaustive(c: Literal["a", "b"]) -> int:
    if c == "a":
        return 1
    elif c == "b":
        return 2
    else:
        assert_never(c)


def not_exhaustive(c: Literal["a", "b"]) -> int:
    if c == "a":
        return 1
    else:
        assert_never(c)  # E: arg-type


def bad_noreturn() -> NoReturn:  # E: empty-body
    pass
