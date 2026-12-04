from typing import Final, Literal

Direction = Literal["north", "south"]


def go(d: Direction) -> None:
    pass


go("north")
go("west")  # E: arg-type
d = "north"
go(d)  # E: arg-type
e: Direction = "south"
go(e)
reveal_type(e)  # R: Literal['south']


def flag(b: Literal[True]) -> None:
    pass


flag(True)
flag(False)  # E: arg-type


def code(n: Literal[1, 2, 3]) -> None:
    pass


code(2)
code(4)  # E: arg-type
x: Literal[-1] = -1
LIMIT: Final = 10
bad: Literal[1.5]  # E: valid-type
