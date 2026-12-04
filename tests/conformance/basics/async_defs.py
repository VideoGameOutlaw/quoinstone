async def fetch(n: int) -> str:
    return n  # E: return-value


async def main(x: int | None) -> int:
    page = await fetch(1)
    await fetch("one")  # E: arg-type
    if x is not None:
        await fetch(x)
        return x + 1
    return 0


class Client:
    async def size(self) -> int:
        return "big"  # E: return-value
