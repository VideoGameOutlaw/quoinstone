import math


class Point:
    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y

    def norm(self) -> float:
        return math.sqrt(self.x * self.x + self.y * self.y)


p = Point(1, 2)
reveal_type(p.x)  # R: float
reveal_type(p.norm())  # R: float
p.z  # E: attr-defined
p.nrom()  # E: attr-defined
print(undefined_name)  # E: name-defined
Point(1)  # E: call-arg
Point(1, 2, 3)  # E: call-arg
Point(x=1, y=2, w=3)  # E: call-arg
reveal_type(math.pi)  # R: float
math.not_a_constant  # E: attr-defined
import nosuchmodule  # E: import-not-found
p.x = "s"  # E: assignment
