x: int = "a"  # type: ignore[assignment]
y: int = "a"  # type: ignore
z: int = "a"  # type: ignore[arg-type]  # E: assignment
len(3)  # type: ignore[arg-type, assignment]
