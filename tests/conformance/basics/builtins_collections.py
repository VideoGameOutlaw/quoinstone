xs = [1, 2, 3]
reveal_type(xs)  # R: list[int]
ys = [1, 2.5]
reveal_type(ys)  # R: list[float]
d = {"a": 1, "b": 2}
reveal_type(d)  # R: dict[str, int]
s = {1, 2}
reveal_type(s)  # R: set[int]
t = (1, "a", None)
reveal_type(t)  # R: tuple[int, str, None]
reveal_type(t[0])  # R: int
reveal_type(t[1:])  # R: tuple[str, None]
t[3]  # E: misc
reveal_type(xs[0])  # R: int
reveal_type(xs[1:])  # R: list[int]
reveal_type(d["a"])  # R: int
reveal_type(d.get("a"))  # R: int | None
reveal_type(d.get("a", 0))  # R: int
xs.append("no")  # E: arg-type
reveal_type(len(xs))  # R: int
reveal_type(sorted(xs))  # R: list[int]
reveal_type(list(range(3)))  # R: list[int]
reveal_type([str(i) for i in xs])  # R: list[str]
reveal_type({k: v for k, v in d.items()})  # R: dict[str, int]
reveal_type(sum(xs))  # R: int
reveal_type(max(xs))  # R: int
reveal_type(" ".join(["a"]))  # R: str
reveal_type("a,b".split(","))  # R: list[str]
reveal_type(enumerate(xs))  # R: enumerate[int]
for i, v in enumerate(["x"]):
    reveal_type(i)  # R: int
    reveal_type(v)  # R: str
for a, b in zip(xs, ["q"]):
    reveal_type(b)  # R: str
len(5)  # E: arg-type
5[0]  # E: index
