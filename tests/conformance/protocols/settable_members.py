from typing import Protocol


class HasSize(Protocol):
    size: float


class ReadSize(Protocol):
    @property
    def size(self) -> float: ...


class IntSize:
    size: int = 0


class FloatSize:
    size: float = 0.0


class Computed:
    @property
    def size(self) -> float:
        return 1.0


def grow(h: HasSize) -> None:
    h.size = h.size * 1.5


def peek(r: ReadSize) -> None: ...


grow(FloatSize())
grow(IntSize())  # E: arg-type
grow(Computed())  # E: arg-type
peek(IntSize())
peek(Computed())
