# Branches of a conditional expression that narrowing rules out are checked quietly, with the
# state from before the test; lambdas, comprehensions and assignment expressions in them used to crash.


def lam(x: int) -> int:
    return 1 if isinstance(x, int) else (lambda: 2)()


def comp(x: int) -> list[int]:
    return [] if isinstance(x, int) else [y for y in [x]]


def walrus(x: int) -> int:
    return 1 if isinstance(x, int) else (y := 2)


def nested(x: int, d: dict[str, int]) -> int:
    return 1 if isinstance(x, int) else (d.get("a") or 3) and (x or (z := 1))
