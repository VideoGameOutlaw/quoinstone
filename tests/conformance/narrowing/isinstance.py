class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def bark(self) -> str:
        return "woof"


def a(x: int | str) -> str:
    if isinstance(x, int):
        reveal_type(x)  # R: int
        return str(x)
    reveal_type(x)  # R: str
    return x


def b(x: int | str | list[int]) -> int:
    if isinstance(x, (int, str)):
        reveal_type(x)  # R: int | str
        return 0
    reveal_type(x)  # R: list[int]
    return len(x)


def c(a: Animal) -> str:
    if isinstance(a, Dog):
        return a.bark()
    return a.bark()  # E: attr-defined


def d(x: object) -> int:
    if isinstance(x, int):
        return x
    return x  # E: return-value


def e(x: int | str) -> None:
    if not isinstance(x, str):
        reveal_type(x)  # R: int


def f(x: bool | str) -> None:
    if isinstance(x, int):
        reveal_type(x)  # R: bool
