# quoinstone: hm
def ident(x):
    return x


def add(a, b):
    return a + b


def scale(v, k):
    return v * k


def twice(f, x):
    return f(f(x))


def compose(f, g):
    return lambda x: f(g(x))


def pick(c, a, b):
    if c:
        return a
    return b


def poly_let():
    i = lambda z: z
    return (i(1), i("s"))


def mean(xs):
    return xs[0] / len(xs)


def uses_attr(o):
    return o.name


reveal_type(ident)  # R: def [T1] (x: T1) -> T1
reveal_type(ident(3))  # R: int
reveal_type(ident("s"))  # R: str
reveal_type(add(1, 2))  # R: int
reveal_type(add("a", "b"))  # R: str
add(1, "b")  # E: type-var
add([1], [2])  # E: type-var
reveal_type(scale(2.0, 3.0))  # R: float
scale("a", "b")  # E: type-var
reveal_type(twice(lambda n: n + 1, 3))  # R: int
reveal_type(compose(str, abs)(-2))  # R: str
reveal_type(pick(True, 1, 2))  # R: int
reveal_type(poly_let())  # R: tuple[int, str]
reveal_type(mean([1, 2]))  # R: float
reveal_type(uses_attr)  # R: def (o: Any) -> Any
