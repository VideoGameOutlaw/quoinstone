from typing import Callable, Optional


xs: list[float] = [1, 2, 3]
reveal_type(xs)  # R: list[float]
m: dict[str, list[int]] = {"a": [], "b": [1]}
o: list[Optional[int]] = [1, None]
f: Callable[[int], str] = lambda n: str(n)
g: Callable[[int], str] = lambda n: n  # E: assignment
h: Callable[[str], int] = lambda s: len(s.upper())
t: tuple[int, str] = (1, "a")
u: tuple[float, ...] = (1, 2.5)
bad: tuple[int, str] = (1, 2)  # E: assignment
k = sorted([3, 1], reverse=True)
reveal_type(k)  # R: list[int]
nested: list[list[float]] = [[1], [2.5]]
empty: dict[str, int] = {}
reveal_type(empty)  # R: dict[str, int]
fs: list[Callable[[int], int]] = [lambda a: a + 1, lambda b: b * 2]
