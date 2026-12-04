from pathlib import Path

import pytest
from expectations import actual, cases, expected


@pytest.mark.parametrize("path", cases(), ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_conformance(path: Path) -> None:
    src = path.read_text()
    want_errors, want_reveals = expected(src)
    got_errors, got_reveals, text = actual(path, hm="# quoinstone: hm" in src)
    assert got_errors == want_errors, "\n".join(text)
    assert got_reveals == want_reveals, "\n".join(text)
