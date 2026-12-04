"""Run with --hm: unannotated functions get polymorphic signatures from Algorithm W."""


def compose(f, g):
    return lambda x: f(g(x))


def add(a, b):
    return a + b


def twice(f, x):
    return f(f(x))


inc = lambda n: n + 1
reveal_type(compose)
reveal_type(add)
reveal_type(twice(lambda s: s + "!", "hi"))
reveal_type(add(2, 3))
add(2, "3")
