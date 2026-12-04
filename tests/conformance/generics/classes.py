from typing import Generic, TypeVar

T = TypeVar("T")


class Box(Generic[T]):
    def __init__(self, item: T) -> None:
        self.item = item

    def get(self) -> T:
        return self.item

    def put(self, item: T) -> None:
        self.item = item


b = Box(3)
reveal_type(b)  # R: Box[int]
reveal_type(b.get())  # R: int
b.put("s")  # E: arg-type
sb: Box[str] = Box("x")
reveal_type(sb.item)  # R: str
bad: Box[int] = Box("x")  # E: arg-type


class Stack[E]:
    def __init__(self) -> None:
        self.items: list[E] = []

    def push(self, e: E) -> None:
        self.items.append(e)

    def pop(self) -> E:
        return self.items.pop()


st: Stack[int] = Stack()
st.push(1)
st.push("a")  # E: arg-type
reveal_type(st.pop())  # R: int


class Pair(Generic[T]):
    def __init__(self, a: T, b: T) -> None:
        self.a = a
        self.b = b

    def swap(self) -> "Pair[T]":
        return Pair(self.b, self.a)


reveal_type(Pair(1, 2).swap())  # R: Pair[int]
x: list[int] = [1]
y: list[float] = x  # E: assignment
z: list[object] = [1, "a"]
