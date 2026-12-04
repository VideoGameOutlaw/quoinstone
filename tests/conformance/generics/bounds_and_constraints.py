from typing import TypeVar


class Shape:
    def area(self) -> float:
        return 0.0


class Square(Shape):
    def __init__(self, s: float) -> None:
        self.s = s

    def area(self) -> float:
        return self.s * self.s


S = TypeVar("S", bound=Shape)
N = TypeVar("N", int, str)


def biggest(a: S, b: S) -> S:
    return a if a.area() >= b.area() else b


def double(x: N) -> N:
    return x + x


reveal_type(biggest(Square(1), Square(2)))  # R: Square
biggest(1, 2)  # E: type-var
reveal_type(double(2))  # R: int
reveal_type(double("ab"))  # R: str
reveal_type(double(True))  # R: int
double(1.5)  # E: type-var


def bad_body(x: N) -> N:
    return x * 2.0  # E: operator, return-value


def bounded_attr(x: S) -> float:
    return x.area()


def bounded_bad(x: S) -> float:
    return x.volume()  # E: attr-defined
