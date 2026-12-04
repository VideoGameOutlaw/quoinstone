def early_return(x: int | None) -> int:
    if x is None:
        return 0
    return x + 1


def reset_after_assignment(x: int | None, y: int | None) -> int:
    if x is not None:
        x = y
        return x  # E: return-value
    return 0


def raise_ends_flow(x: str | None) -> str:
    if x is None:
        raise ValueError("no")
    return x


def loop_join(xs: list[int]) -> None:
    v = None
    for x in xs:
        if x > 2:
            v = x
    reveal_type(v)  # R: int | None


def branch_join(c: bool) -> None:
    if c:
        r = 1
    else:
        r = 2
    reveal_type(r)  # R: int


def try_except(s: str) -> int:
    try:
        n = int(s)
    except ValueError:
        return -1
    return n


def literal_eq(m: int | None) -> int:
    if m == None:  # noqa: E711
        return 0
    return m


def continue_break(xs: list[int | None]) -> int:
    total = 0
    for x in xs:
        if x is None:
            continue
        total += x
    return total


def walrus(xs: list[int]) -> int:
    if (n := len(xs)) > 1:
        return n
    return 0


def missing_return(x: int) -> int:  # E: return
    if x > 0:
        return 1


def no_missing_return(x: int) -> int:
    if x > 0:
        return 1
    else:
        return 2


def stub_body() -> int:  # E: empty-body
    ...
