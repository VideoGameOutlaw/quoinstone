from typing import Callable


def run(f: Callable[[int, str], bool], n: int) -> bool:
    return f(n, "x")


def ok(a: int, b: str) -> bool:
    return True


def wider(a: float, b: object) -> bool:
    return False


def narrower(a: bool, b: str) -> bool:
    return a


def short(a: int) -> bool:
    return True


def defaults(a: int, b: str, c: int = 0) -> bool:
    return True


run(ok, 1)
run(wider, 1)
run(narrower, 1)  # E: arg-type
run(short, 1)  # E: arg-type
run(defaults, 1)
run(lambda a, b: a > 0, 1)


def call_any(f: Callable[..., int]) -> int:
    return f(1, 2, 3)


call_any(len)
call_any(str)  # E: arg-type
x = 3
x()  # E: operator


def kw(*, name: str) -> None:
    pass


kw(name="a")
kw("a")  # E: call-arg


def star(*args: int, **kwargs: str) -> None:
    reveal_type(args)  # R: tuple[int, ...]
    reveal_type(kwargs)  # R: dict[str, str]


star(1, 2, a="x")
star("s")  # E: arg-type
