class Base:
    def __init__(self, name: str) -> None:
        self.name = name

    def describe(self) -> str:
        return self.name

    def size(self, scale: int) -> int:
        return scale


class Child(Base):
    def describe(self) -> str:
        return "child " + super().describe()

    def size(self, scale: str) -> int:  # E: override
        return 1


class Other(Base):
    def describe(self) -> int:  # E: override
        return 1


def use(b: Base) -> str:
    return b.describe()


use(Child("c"))
reveal_type(Child("c").name)  # R: str
x: Base = Child("x")
y: Child = Base("y")  # E: assignment


class A:
    def who(self) -> str:
        return "A"


class B(A):
    pass


class C(A):
    def who(self) -> str:
        return "C"


class D(B, C):
    pass


reveal_type(D().who())  # R: str


class Counter:
    count: int = 0

    def bump(self) -> "Counter":
        self.count += 1
        return self

    @classmethod
    def make(cls) -> "Counter":
        return cls()

    @staticmethod
    def zero() -> int:
        return 0

    @property
    def doubled(self) -> int:
        return self.count * 2


reveal_type(Counter().bump().bump())  # R: Counter
reveal_type(Counter.make())  # R: Counter
reveal_type(Counter.zero())  # R: int
reveal_type(Counter().doubled)  # R: int
Counter().doubled()  # E: operator
