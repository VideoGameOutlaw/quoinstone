"""Generic functions and classes, bounded and constrained type variables."""
from typing import Callable, Generic, Iterable, TypeVar

T = TypeVar("T")
K = TypeVar("K")
Num = TypeVar("Num", int, float)


class Stack(Generic[T]):
    def __init__(self) -> None:
        self.items: list[T] = []

    def push(self, item: T) -> None:
        self.items.append(item)

    def pop(self) -> T:
        return self.items.pop()


def group_by(xs: Iterable[T], key: Callable[[T], K]) -> dict[K, list[T]]:
    out: dict[K, list[T]] = {}
    for x in xs:
        out.setdefault(key(x), []).append(x)
    return out


def total(xs: list[Num]) -> Num:
    acc = xs[0]
    for x in xs[1:]:
        acc = acc + x
    return acc


s: Stack[int] = Stack()
s.push(1)
s.push("two")
groups = group_by(["apple", "avocado", "banana"], lambda w: w[0])
reveal_type(groups)
reveal_type(total([1.5, 2.5]))
total(["a", "b"])
