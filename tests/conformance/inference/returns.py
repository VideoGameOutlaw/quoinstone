def inferred(x: int):
    if x > 0:
        return x
    return "neg"


reveal_type(inferred(1))  # R: int | str


def maybe(x: int):
    if x:
        return x


reveal_type(maybe(1))  # R: int | None


def nothing(x: int):
    print(x)


reveal_type(nothing(1))  # R: None


def recursive(n: int):
    if n == 0:
        return 1
    return n * recursive(n - 1)


reveal_type(recursive(3))  # R: int


class K:
    def __init__(self) -> None:
        self.v = [1, 2]

    def total(self):
        return sum(self.v)


reveal_type(K().total())  # R: int
reveal_type(K().v)  # R: list[int]


def gen(n: int):
    for i in range(n):
        yield i


reveal_type(gen(2))  # R: Generator[int, None, None]
