from dataclasses import dataclass


@dataclass
class Base:
    a: int
    b: str = "x"


@dataclass
class Child(Base):
    c: float = 0.0


Child(1, "y", 2.5)
Child(1)
Child("one")  # E: arg-type
Child(1, "y", 2.5, 4)  # E: call-arg


@dataclass
class Plain:
    a: int


@dataclass
class Extended(Plain):
    b: str


Extended(1, "s")
Extended("s")  # E: arg-type, call-arg


@dataclass
class Misordered:
    a: int = 0
    b: str  # E: misc


@dataclass
class Late(Base):
    d: int  # E: misc


@dataclass(kw_only=True)
class Options:
    verbose: bool = False
    name: str


Options(name="x")
Options("x")  # E: call-arg, call-arg


@dataclass
class Holder[T]:
    item: T


@dataclass
class IntHolder(Holder[int]):
    label: str = ""


IntHolder(1, "a")
IntHolder("a")  # E: arg-type
