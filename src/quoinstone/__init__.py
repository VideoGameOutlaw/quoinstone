"""Quoinstone: a static type checker with type inference for a subset of Python."""

from .diagnostics import Diagnostic
from .driver import Result, check_paths, check_source

__all__ = ["Diagnostic", "Result", "check_paths", "check_source"]
__version__ = "0.1.0"
