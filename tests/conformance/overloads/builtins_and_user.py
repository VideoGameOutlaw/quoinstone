from typing import overload


@overload
def describe(x: int) -> int: ...
@overload
def describe(x: str) -> str: ...
def describe(x: int | str) -> int | str:
    return x


reveal_type(describe(1))  # R: int
reveal_type(describe("a"))  # R: str
describe(1.5)  # E: call-overload


@overload
def general_first(x: object) -> str: ...
@overload
def general_first(x: int) -> int: ...  # E: overload-cannot-match
def general_first(x: object) -> object:
    return x


reveal_type(general_first(3))  # R: int
reveal_type(general_first("s"))  # R: str
reveal_type(next(iter([1])))  # R: int
reveal_type(next(iter([1]), None))  # R: int | None
reveal_type(sum([1.5, 2.5]))  # R: float
reveal_type(sum([True, False]))  # R: int
reveal_type(divmod(7, 2))  # R: tuple[int, int]
reveal_type(divmod(7.0, 2))  # R: tuple[float, float]
reveal_type(min(1, 2))  # R: int
reveal_type(max([1.5]))  # R: float
reveal_type(list(zip([1], ["a"])))  # R: list[tuple[int, str]]
reveal_type(list(map(str, [1, 2])))  # R: list[str]
reveal_type(list(filter(None, [1, None])))  # R: list[int]
