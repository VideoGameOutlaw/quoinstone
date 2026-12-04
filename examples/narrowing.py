"""Flow-sensitive narrowing: None checks, isinstance, early returns and loops."""


def parse_port(text: str | None) -> int:
    if text is None:
        return 8080
    value = text.strip()
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


def describe(item: int | str | list[int]) -> str:
    if isinstance(item, int):
        return f"number {item + 1}"
    elif isinstance(item, str):
        return item.upper()
    total = sum(item)
    return str(total)


def first_even(xs: list[int]) -> int | None:
    found = None
    for x in xs:
        if x % 2 == 0:
            found = x
            break
    return found


def careless(name: str | None) -> str:
    return name.title()


port = parse_port(" 9000 ")
maybe = first_even([3, 5, 8])
reveal_type(maybe)
if maybe is not None:
    reveal_type(maybe)
