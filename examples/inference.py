"""Return types inferred from bodies, bidirectional inference into lambdas and literals."""
from typing import Callable


def mean(xs: list[float]):
    if not xs:
        return None
    return sum(xs) / len(xs)


def apply_all(fs: list[Callable[[int], int]], x: int) -> list[int]:
    return [f(x) for f in fs]


m = mean([1, 2, 3])
reveal_type(m)
results = apply_all([lambda n: n + 1, lambda n: n * 2], 10)
reveal_type(results)
weights: dict[str, float] = {"a": 1, "b": 2.5}
pairs = [(k, v) for k, v in weights.items()]
reveal_type(pairs)
print(m + 1)
