"""Structural subtyping with Protocols, and method overrides."""
from typing import Protocol


class Shape(Protocol):
    def area(self) -> float: ...


class Square:
    def __init__(self, side: float) -> None:
        self.side = side

    def area(self) -> float:
        return self.side * self.side


class Circle:
    def __init__(self, r: float) -> None:
        self.r = r

    def area(self) -> float:
        return 3.14159 * self.r * self.r


class Label:
    def area(self) -> str:
        return "n/a"


def total_area(shapes: list[Shape]) -> float:
    return sum([s.area() for s in shapes])


class Base:
    def scale(self, factor: float) -> "Base":
        return self


class Bad(Base):
    def scale(self, factor: int) -> "Bad":
        return self


total_area([Square(2), Circle(1)])
total_area([Label()])
