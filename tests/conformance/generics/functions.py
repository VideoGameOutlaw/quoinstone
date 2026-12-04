from typing import Callable, Iterable, Sequence, TypeVar

T = TypeVar("T")
S = TypeVar("S")


def first(xs: Sequence[T]) -> T:
    return xs[0]


def identity(x: T) -> T:
    return x


def apply(f: Callable[[T], S], x: T) -> S:
    return f(x)


def mapl(f: Callable[[T], S], xs: Iterable[T]) -> list[S]:
    return [f(x) for x in xs]


reveal_type(first([1, 2]))  # R: int
reveal_type(first("abc"))  # R: str
reveal_type(identity(3))  # R: int
reveal_type(identity(None))  # R: None
reveal_type(apply(str, 3))  # R: str
reveal_type(apply(lambda n: n * 2, 3))  # R: int
reveal_type(mapl(lambda s: len(s), ["a"]))  # R: list[int]
reveal_type(identity([1]))  # R: list[int]


def pair(a: T, b: T) -> list[T]:
    return [a, b]


reveal_type(pair(1, "a"))  # R: list[int | str]
reveal_type(pair(1, 2.0))  # R: list[float]


def body(x: T) -> T:
    return 1  # E: return-value


def pep695[U](x: U, n: int) -> list[U]:
    return [x] * n


reveal_type(pep695("s", 2))  # R: list[str]
