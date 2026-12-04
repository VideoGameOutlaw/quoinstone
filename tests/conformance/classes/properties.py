from dataclasses import dataclass, field


class Temperature:
    def __init__(self) -> None:
        self._c = 0.0

    @property
    def celsius(self) -> float:
        return self._c

    @celsius.setter
    def celsius(self, value: float) -> None:
        self._c = value

    @property
    def kelvin(self) -> float:
        return self._c + 273.15


t = Temperature()
reveal_type(t.celsius)  # R: float
t.celsius = 21.5
t.celsius = "warm"  # E: assignment
t.kelvin = 300.0  # E: misc
reveal_type(t.celsius + 1)  # R: float


class Counter:
    def __init__(self) -> None:
        self.hits = 0


Counter.hits  # E: misc


@dataclass(frozen=True)
class Frozen:
    name: str
    tags: list[str] = field(default_factory=list)


fz = Frozen("a")
fz.name = "b"  # E: misc
reveal_type(fz.tags)  # R: list[str]
