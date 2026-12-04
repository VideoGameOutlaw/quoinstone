from typing import Iterable, Iterator, Protocol, Sized


class Greeter(Protocol):
    def greet(self, name: str) -> str: ...


class English:
    def greet(self, name: str) -> str:
        return "hello " + name


class Wrong:
    def greet(self, name: int) -> str:
        return "?"


class Missing:
    def wave(self) -> None:
        pass


def welcome(g: Greeter) -> str:
    return g.greet("ann")


welcome(English())
welcome(Wrong())  # E: arg-type
welcome(Missing())  # E: arg-type


class Countdown:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self) -> Iterator[int]:
        return iter(range(self.n))

    def __len__(self) -> int:
        return self.n


def total(xs: Iterable[int]) -> int:
    return sum(xs)


total(Countdown(3))
reveal_type([x for x in Countdown(3)])  # R: list[int]
len(Countdown(2))


def size(s: Sized) -> int:
    return len(s)


size([1])
size(3)  # E: arg-type


class HasName(Protocol):
    name: str


class Person:
    def __init__(self) -> None:
        self.name = "p"


def show(x: HasName) -> str:
    return x.name


show(Person())
show(3)  # E: arg-type
