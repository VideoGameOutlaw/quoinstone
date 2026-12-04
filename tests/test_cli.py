import json
import subprocess
import sys
from pathlib import Path

from quoinstone import check_source
from quoinstone.cli import main

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "quoinstone", *args], capture_output=True, text=True, cwd=ROOT,
                          env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""})


def test_exit_codes(tmp_path: Path) -> None:
    good = tmp_path / "good.py"
    good.write_text("x: int = 1\n")
    bad = tmp_path / "bad.py"
    bad.write_text("x: int = 'a'\n")
    assert main(["check", str(good)]) == 0
    assert main(["check", str(bad)]) == 1
    assert main(["check", str(tmp_path / "missing.py")]) == 2


def test_text_output_and_summary(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("def f(x: int) -> str:\n    return x\n")
    p = run("check", str(f))
    assert p.returncode == 1
    assert f"{f}:2:12: error: Incompatible return value type (got \"int\", expected \"str\")  [return-value]" in p.stdout
    assert "Found 1 error in 1 file (checked 1 file)" in p.stdout


def test_json_output(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("def f(s: str | None) -> None:\n    s.upper()\n")
    p = run("check", "--json", str(f))
    data = json.loads(p.stdout)
    [d] = data["diagnostics"]
    assert d["code"] == "union-attr"
    assert (d["line"], d["column"], d["end_line"], d["end_column"]) == (2, 5, 2, 12)
    assert "is not None" in d["suggestion"]
    assert data["summary"] == {"errors": 1, "notes": 0, "files": 1}


def test_reveal_flag_lists_every_name(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("x = [1]\ny = x[0]\n")
    p = run("check", "--reveal", str(f))
    assert f"{f}:1:1: x: list[int]" in p.stdout
    assert f"{f}:2:1: y: int" in p.stdout
    assert f"{f}:2:5: x: list[int]" in p.stdout


def test_columns_count_characters_not_bytes() -> None:
    res = check_source("s = 'ééé'; t: int = s\n")
    [d] = res.diagnostics
    assert (d.column, d.end_column) == (21, 22)


def test_syntax_error_is_a_diagnostic(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("def f(:\n")
    p = run("check", str(f))
    assert p.returncode == 1 and "[syntax]" in p.stdout


def test_trace_json_has_cfg_states(tmp_path: Path) -> None:
    f = tmp_path / "m.py"
    f.write_text("def f(x: int | None) -> int:\n    if x is None:\n        return 0\n    return x\n")
    p = run("trace", str(f))
    data = json.loads(p.stdout)
    fn = next(fn for fn in data["functions"] if fn["name"] == "f")
    true_edge = next(e for e in fn["edges"] if e["cond"] == "x is None" and e["positive"])
    false_edge = next(e for e in fn["edges"] if e["cond"] == "x is None" and not e["positive"])
    assert true_edge["state"]["x"] == "None"
    assert false_edge["state"]["x"] == "int"


def test_directory_and_imports(tmp_path: Path) -> None:
    (tmp_path / "lib.py").write_text("def double(n: int) -> int:\n    return n * 2\n")
    (tmp_path / "app.py").write_text("from lib import double\nreveal_type(double(2))\ndouble('x')\n")
    p = run("check", str(tmp_path))
    assert 'Revealed type is "int"' in p.stdout
    assert "[arg-type]" in p.stdout
    assert "checked 2 files" in p.stdout


def test_source_encodings(tmp_path: Path) -> None:
    latin = tmp_path / "latin.py"
    latin.write_bytes(b"# -*- coding: latin-1 -*-\ns = 'caf\xe9'\nn: int = s\n")
    bom = tmp_path / "bom.py"
    bom.write_bytes(b"\xef\xbb\xbfn: int = 'a'\n")
    broken = tmp_path / "broken.py"
    broken.write_bytes(b"s = '\xff\xfe'\n")
    p = run("check", str(latin), str(bom), str(broken))
    assert p.returncode == 1 and "Traceback" not in p.stderr
    assert f"{latin}:3:10: error: Incompatible types in assignment" in p.stdout
    assert f"{bom}:1:10: error: Incompatible types in assignment" in p.stdout
    assert f"{broken}:1:1: error: cannot decode the file" in p.stdout


def test_deeply_nested_expressions_do_not_crash() -> None:
    res = check_source("x: str = " + " + ".join(["1"] * 3000) + "\n")
    assert [(d.line, d.code) for d in res.diagnostics] == [(1, "assignment")]
    # Too deep for CPython 3.12's parser ("syntax"); 3.14 parses it on the checker's large stack, and the
    # checker then reports that it gave up ("misc"). Either way: one clean diagnostic, no traceback.
    res = check_source("x = " + "+".join(["1"] * 40000) + "\n")
    assert [d.code for d in res.diagnostics] in (["syntax"], ["misc"])


def test_circular_imports(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("from b import Child\nclass Base:\n    def hello(self) -> str:\n        return 'hi'\n"
                                   "def use() -> int:\n    return Child().hello()\n")
    (tmp_path / "b.py").write_text("from a import Base\nclass Child(Base):\n    pass\nx: str = Child().hello()\n")
    p = run("check", str(tmp_path))
    assert p.returncode == 1
    assert "has no attribute" not in p.stdout
    assert f"{tmp_path / 'a.py'}:6:12: error: Incompatible return value type" in p.stdout
    assert "Found 1 error" in p.stdout
