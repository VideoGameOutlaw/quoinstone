a = 1
a = "x"  # E: assignment
b = None
b = 3
reveal_type(b)  # R: int
c: int | None = None
reveal_type(c)  # R: None
c = 4
reveal_type(c)  # R: int
x, y = 1, "s"
reveal_type(x)  # R: int
reveal_type(y)  # R: str
p, q = (1, 2, 3)  # E: misc
first, *rest = [1, 2, 3]
reveal_type(rest)  # R: list[int]
n = 0
n += 1
n += "s"  # E: operator
lst: list[int] = []
lst += [1]
