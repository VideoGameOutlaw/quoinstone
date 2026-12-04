from typing import Self


class Shape:
    def scaled(self, k: float) -> Self:
        return self

    def fresh(self) -> Self:
        return Shape()  # E: return-value

    def same_kind(self) -> Self:
        return type(self)()

    @classmethod
    def make(cls) -> Self:
        return cls()


class Circle(Shape):
    def area(self) -> float:
        return 3.14


reveal_type(Circle().scaled(2.0))  # R: Circle
reveal_type(Circle.make())  # R: Circle
reveal_type(Circle().make())  # R: Circle
reveal_type(Circle().same_kind())  # R: Circle
Circle.make().area()
