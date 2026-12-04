def f(x: float) -> float:
    return x * 2


def c(z: complex) -> complex:
    return z


f(1)
f(True)
c(1)
c(2.5)
reveal_type(1 + 2)  # R: int
reveal_type(1 + 2.0)  # R: float
reveal_type(2.0 + 1)  # R: float
reveal_type(1 / 2)  # R: float
reveal_type(7 // 2)  # R: int
reveal_type(1j + 1)  # R: complex
reveal_type(True + 1)  # R: int
n: int = 3.5  # E: assignment
x: float = 1
reveal_type(x)  # R: float
"a" + 1  # E: operator
reveal_type("a" * 3)  # R: str
reveal_type(-5)  # R: Literal[-5]
reveal_type(abs(-2.5))  # R: float
reveal_type(round(2.5))  # R: int
reveal_type(round(2.5, 1))  # R: float
