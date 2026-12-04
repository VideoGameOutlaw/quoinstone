from dataclasses import dataclass
from typing import Callable, Self


@dataclass
class Point:
    x: int
    y: int = 0


p = Point(1)
reveal_type(p.x)  # R: int
Point(1, 2)
Point("a")  # E: arg-type
Point()  # E: call-arg


class Builder:
    def __init__(self) -> None:
        self.parts: list[str] = []

    def add(self, s: str) -> Self:
        self.parts.append(s)
        return self


class Html(Builder):
    pass


reveal_type(Html().add("a").add("b"))  # R: Html


def call_it(f: Callable[[], int] | int) -> int:
    if callable(f):
        return f()
    reveal_type(f)  # R: int
    return f


def handler(s: str) -> int:
    try:
        n = int(s)
    except (ValueError, TypeError) as e:
        reveal_type(e)  # R: ValueError | TypeError
        n = None  # E: assignment
    return n
