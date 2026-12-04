"""Diagnostics, ``# type: ignore[code]`` comments and output formats."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass

CODES = {
    "arg-type": "an argument has the wrong type",
    "assert-type": "assert_type found a different type",
    "assignment": "the assigned value does not fit the declared type",
    "attr-defined": "the attribute does not exist",
    "call-arg": "wrong number or names of arguments",
    "call-overload": "no overload accepts the arguments",
    "dict-item": "a dict display entry has the wrong type",
    "import-not-found": "the module is not known",
    "index": "the value cannot be indexed that way",
    "list-item": "a list display item has the wrong type",
    "misc": "other errors",
    "name-defined": "the name is not defined",
    "operator": "the operator or call is not supported for the operand types",
    "override": "a method override breaks the base class signature",
    "return": "the function can reach its end without returning",
    "return-value": "the returned value does not fit the declared return type",
    "syntax": "the file does not parse",
    "type-var": "a type variable got a value outside its bound or constraints",
    "typeddict-item": "a TypedDict key is missing or its value has the wrong type",
    "typeddict-unknown-key": "a TypedDict display or call names a key the TypedDict does not have",
    "empty-body": "a function whose body is only `...`, `pass` or a docstring promises a value it never returns",
    "overload-cannot-match": "an overload can never be chosen because an earlier one accepts everything it does",
    "union-attr": "the attribute is missing on some members of a union",
    "valid-type": "the annotation is not a valid type",
}


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    column: int  # 1-based, in characters
    end_line: int
    end_column: int  # exclusive, 1-based
    severity: str  # error or note
    code: str
    message: str
    suggestion: str | None = None

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.path, self.line, self.column, self.message)

    def to_text(self) -> str:
        code = f"  [{self.code}]" if self.severity == "error" else ""
        out = f"{self.path}:{self.line}:{self.column}: {self.severity}: {self.message}{code}"
        if self.suggestion:
            out += f"\n{self.path}:{self.line}:{self.column}: note: {self.suggestion}"
        return out

    def to_json(self) -> dict[str, object]:
        return {
            "path": self.path, "line": self.line, "column": self.column, "end_line": self.end_line,
            "end_column": self.end_column, "severity": self.severity, "code": self.code,
            "message": self.message, "suggestion": self.suggestion,
        }


def char_col(line_text: str, byte_col: int) -> int:
    """Convert the UTF-8 byte offset that ``ast`` reports into a character offset."""
    if line_text.isascii():
        return byte_col
    return len(line_text.encode("utf-8")[:byte_col].decode("utf-8", "replace"))


def span(lines: list[str], node: ast.AST) -> tuple[int, int, int, int]:
    line = getattr(node, "lineno", 1)
    col = getattr(node, "col_offset", 0)
    end_line = getattr(node, "end_lineno", None) or line
    end_col = getattr(node, "end_col_offset", None)
    text = lines[line - 1] if 0 < line <= len(lines) else ""
    etext = lines[end_line - 1] if 0 < end_line <= len(lines) else ""
    c = char_col(text, col) + 1
    if end_col is None:
        ec = c + 1
    else:
        ec = char_col(etext, end_col) + 1
    return line, c, end_line, ec


_IGNORE = re.compile(r"#\s*type:\s*ignore(?:\[([a-z0-9\-, ]+)\])?")


def ignore_comments(source: str) -> dict[int, set[str] | None]:
    """Map line -> ignored codes (``None`` means every code) from ``# type: ignore`` comments."""
    out: dict[int, set[str] | None] = {}
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError):
        return out
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        m = _IGNORE.match(tok.string)
        if not m:
            continue
        line = tok.start[0]
        if m.group(1) is None:
            out[line] = None
        else:
            codes = {c.strip() for c in m.group(1).split(",") if c.strip()}
            prev = out.get(line, set())
            out[line] = None if prev is None and line in out else (prev or set()) | codes
    return out


def apply_ignores(diags: list[Diagnostic], ignores: dict[int, set[str] | None]) -> list[Diagnostic]:
    out = []
    for d in diags:
        if d.severity == "error" and d.line in ignores:
            codes = ignores[d.line]
            if codes is None or d.code in codes:
                continue
        out.append(d)
    return out
