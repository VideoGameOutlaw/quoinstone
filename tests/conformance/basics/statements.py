from typing import Iterator

count = 0


def bump() -> None:
    global count
    count = "many"  # E: assignment
    count = count + 1
    for count in ["x", "y"]:  # E: assignment
        pass


def outer() -> int:
    n = 0

    def inner() -> None:
        nonlocal n
        n = None  # E: assignment

    inner()
    return n


def defaults(a: int = "zero", b: str = None, *, c: float = 1) -> None: ...  # E: assignment, assignment


def deleted() -> int:
    v = 1
    del v
    return v  # E: misc


def raising(flag: bool) -> None:
    if flag:
        raise 404  # E: misc
    raise ValueError("bad") from None


def removing(d: dict[str, int], xs: list[int]) -> None:
    del d["k"]
    del d[0]  # E: arg-type
    del xs[0]


def numbers() -> Iterator[int]:
    yield 1
    yield "two"  # E: misc
    yield from ["three"]  # E: misc


def first_long(words: list[str], w: str | None) -> int:
    if w in words:
        return len(w)
    return 0


def doubled(xs: list[int]) -> list[int]:
    return [y for x in xs if (y := x * 2) > 2]


pair = (1, "a") + (2.5,)
reveal_type(pair)  # R: tuple[int, str, float]
