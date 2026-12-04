from typing import Generic, TypeVar

T = TypeVar("T")


class Stack(Generic[T]):
    def __init__(self) -> None:
        self.items: list[T] = []

    def push(self, x: T) -> None:
        self.items.append(x)


class Box[U]:
    def __init__(self, v: U) -> None:
        self.v = v


s = Stack[int]()
reveal_type(s)  # R: Stack[int]
s.push("a")  # E: arg-type
Box[int]("s")  # E: arg-type
b = Box[str]("s")
reveal_type(b.v)  # R: str
