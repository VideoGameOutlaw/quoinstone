# Quoinstone

Quoinstone is a static type checker with flow-sensitive type inference for a substantial subset of Python, written in pure standard-library Python.

[Open the live demo](https://videogameoutlaw.github.io/quoinstone/)

![The demo page: an example program with every name hoverable, its inferred type in a side panel, the diagnostics list, and the control-flow graph stepper below.](docs/page.png)

> Built by Claude Opus 5.5, published as an experiment.

Python 3.12 or later, no runtime dependencies. It parses with the standard `ast` module and ships its own hand-written stubs for the builtins and a few stdlib modules. It is a study of how a checker works, not a replacement for mypy or pyright.

## Features

- **Types.** `int`/`float`/`complex` promotion, `bool`, `str`, `bytes`, `None`, fixed and variadic tuples, `list`/`dict`/`set`, `Callable` (including `Callable[..., R]`), unions and `Optional`, `Literal`, class-based `TypedDict` (total only, with inheritance), user classes with inheritance, C3 method resolution, `super()`, `@property` (with setters; assigning to a read-only property is an error), `@classmethod`, `@staticmethod`, `@dataclass` (inherited fields, field order, `frozen`, `kw_only`, `field`), `Protocol` (structural, including settable attribute members and method signatures), generic functions and classes with `TypeVar` (bounded, constrained, variance on stubs) and PEP 695 syntax (`def f[T]`, `class Box[T]`, `type X = ...`), `@overload` (with union math and `Any` arguments as in mypy), `Self`, explicit class arguments (`Box[int](1)`), `Any` versus `object`, `Never`/`NoReturn`, `assert_never`, `cast`, `assert_type`, `reveal_type`.
- **Inference.** Bidirectional: the expected type flows into list, set, dict and tuple displays, lambdas and generic calls. Branches join to unions. Narrowing is flow-sensitive over a control-flow graph: `isinstance` (with tuples), `is None`/`is not None`, `==`/`!=` against literals, truthiness, `callable`, `and`/`or`/`not`, early `return`/`raise`/`continue`/`break`, `assert`, `while` loops to a fixed point, `try`/`except`, NoReturn calls, `x in container` (drops `None`). `del x` makes later reads an error. Parameter defaults, `yield` values, `raise` operands and assignments through `global`/`nonlocal` are checked. Return types of unannotated functions are inferred from their bodies (recursion included). Unannotated `self.x = ...` attributes take the type assigned in `__init__`.
- **Hindley-Milner mode** (`--hm`): fully unannotated top-level functions in a small pure fragment get polymorphic signatures from Algorithm W with let-polymorphism; operator constraints become constrained TypeVars.
- **Diagnostics** with line/column ranges (columns count characters, not bytes), mypy-compatible error codes, suggestions (`did you mean "append"?`, how to narrow an Optional, why `list` is invariant), `# type: ignore` and `# type: ignore[code]`, text and JSON output.
- **A browser page** that replays recorded output for six example programs: hover any name to see its type at that point, step through the CFG blocks of a function with the narrowed state on entry and on every edge, and read the diagnostics.

## Quick start

```
pip install -e .
quoinstone check examples/narrowing.py
quoinstone check --json src_dir/            # every *.py under the directory
quoinstone check --reveal examples/inference.py   # also print the type of every name occurrence
quoinstone check --hm examples/hindley_milner.py
quoinstone trace examples/narrowing.py       # diagnostics, types and CFG states as JSON
```

Exit status: 0 when there are no errors, 1 when there are errors (syntax errors included), 2 for usage errors such as a missing path.

```
$ quoinstone check examples/narrowing.py
examples/narrowing.py:32:12: error: Item "None" of "str | None" has no attribute "title"  [union-attr]
examples/narrowing.py:32:12: note: use `is not None` or an `if` check to narrow the union first
examples/narrowing.py:37:1: note: Revealed type is "int | None"
examples/narrowing.py:39:5: note: Revealed type is "int"
Found 1 error in 1 file (checked 1 file)

$ quoinstone check --hm examples/hindley_milner.py
examples/hindley_milner.py:17:1: note: Revealed type is "def [T1, T2, T3] (f: def (T1) -> T2, g: def (T3) -> T1) -> def (T3) -> T2"
examples/hindley_milner.py:18:1: note: Revealed type is "def [T1] (a: T1, b: T1) -> T1"
...
examples/hindley_milner.py:21:1: error: Value of type variable "T1" of "add" cannot be "int | str"  [type-var]
```

From Python: `quoinstone.check_source(text)` and `quoinstone.check_paths([Path(...)])` return a `Result` with `diagnostics`, `hovers` (the type at every name) and, with `trace=True`, the CFG of every function.

## How it works

1. **Semantic analysis** (`semanal.py`) builds a symbol table per module in three passes: names; then type variables and class headers in base-class order (so generic bases resolve), with type aliases; then class bodies, method signatures and attributes declared through `self`. The stub files in `src/quoinstone/stubs/` go through the same analyzer; `typing` and `collections.abc` are synthesised and re-export the stub ABCs.
2. **Control-flow graphs** (`cfg.py`). Each function body becomes basic blocks. Conditions are split into their `and`/`or`/`not` atoms, so every branch edge carries one atomic test and the polarity in which it held. `while True` has no false edge; `return`, `raise`, `break` and `continue` end blocks; every block inside a `try` has an exception edge to each handler.
3. **Dataflow** (`checker.py`). The state is a map from local names to their current (narrowed) types. The transfer function of an edge narrows by its condition (`narrow.py`); where edges meet, states join by union, with members dropped when another member nominally contains them (`bool` into `int`). Acyclic graphs are checked in one pass in reverse postorder. Graphs with loops iterate a worklist to a fixed point without reporting, widening a variable to its declared type after 12 visits to a block, then run one final pass that reports diagnostics and records types. Unreachable blocks are not checked, as in mypy.
4. **Declared types.** An annotation declares a variable's type; otherwise the first assignment does (with literal types widened, and `x = None` followed by another assignment becomes `Optional`). Assigning to a variable whose declared type is a union narrows it to the assigned type; this is what resets narrowing after `x = y`.
5. **Expressions** (`expr.py`, `displays.py`) are checked with an optional expected type. Generic calls are solved by constraint collection: the expected return type gives upper bounds, then non-lambda arguments give lower bounds, then lambdas are checked against the partially solved parameter types and add their own constraints. An expected type, or an invariant position, decides a variable; otherwise lower bounds join (`int` absorbed by `float`). Bounds and constraint lists are then enforced. Overloads (`overloads.py`) are tried quietly; a union argument is split across the items when no item takes it whole, and an `Any` argument that matches items with different results gives `Any`. Among the matches the one whose parameters are at least as specific as every other wins, and an earlier overload that makes a later one unreachable is reported, as mypy does.
6. **Constrained TypeVars** are checked the way mypy does it: the body of `def f(x: N) -> N` with `N = TypeVar("N", int, str)` is checked once per constraint.
7. **Lazy return inference.** Calling a function with no return annotation checks that function first (memoised); a recursive call contributes `Never` to the join.

The rules, the narrowing algorithm and the HM fragment are written out in [docs/DESIGN.md](docs/DESIGN.md).

## Testing and measured numbers

```
pip install -e ".[dev]"
python -m pytest -q                  # 51 tests, about 12 s
ruff check src tests bench && mypy
python bench/planted_bugs.py         # 5/5 planted bugs caught
python bench/fuzz.py --seeds 200     # soundness fuzzing
python bench/differential.py         # against mypy, when mypy is installed
python bench/perf.py                 # throughput on a generated 50,000-line corpus
cd web && npm ci && sh build.sh && npx playwright test
```

All numbers below were measured on a 2013 Mac Pro (Xeon E5-1680 v2, macOS 15, Python 3.14) under other load. Counts are exact; times vary from run to run.

- **Conformance suite**: 32 hand-written files in `tests/conformance/`, one directory per feature, with 261 inline expectations (`# E: code` for an error, `# R: type` for a `reveal_type` result). Every other line must be clean, so the suite also checks for false positives.
- **Differential testing against mypy 2.4.1** (installed into a scratch virtual environment as a dev-only oracle; pyright was not available and was not installed). Corpus: the conformance files except the HM ones, the examples, the 197 small spot-check programs in `bench/spot_checks.txt` (written by hand across features, separately from the conformance suite), 150 generated programs and one mutant of each, 534 files in all (`python bench/differential.py --generated 150`). Quoinstone reported 417 errors and mypy 490. 403 of Quoinstone's errors have the same line and code as a mypy error, and 453 of the 534 files have identical error sets. Triage of the rest, from `bench/results/differential.json`:
  - 65 mypy-only `var-annotated`: mypy asks for an annotation on empty displays with no context, such as `[v + 1 for v in []]`. Quoinstone gives them `list[Any]`. A policy difference; mypy's rule is stricter.
  - 13 mypy-only `no-untyped-def` and 3 Quoinstone-only errors that follow from return inference (`print(m + 1)` with `m: float | None` from an unannotated function; a generator and a recursive function whose inferred results are misused). mypy treats those results as `Any`. A policy difference; the programs can indeed fail.
  - 3 Quoinstone-only `return-value` from known limits: no narrowing of attributes (`if a.n is not None: return a.n`), and narrowed types are not carried into a nested function or lambda. These are false positives.
  - 6 errors on the same line with another code: both reject the program but blame it differently, for example `[call-overload]` where mypy reports `[arg-type]` after trying union math, or `[assignment]` where mypy reports the argument of `list(d.keys())`.
  - The rest are single cases: `del v` then `return v` (Quoinstone reports the read of a deleted variable; mypy 2.4 does not here), mypy's `func-returns-value` for using the result of a `-> None` function (not implemented), and the redefinition in `classes/dataclass_self.py` (`n = int(s)` in a `try`, then `n = None` in the handler: Quoinstone reports the second assignment, mypy widens `n` and reports the later `return n`).
  - The spot checks found real bugs, now fixed and covered by conformance files: a property with a setter took the setter's type (`None`); read-only properties and frozen dataclass fields could be assigned; dataclass constructors ignored inherited fields and field order; `Box[int](...)` was `Any`; `Self` was the class itself inside method bodies, so `return Shape()` passed where `Self` was promised; `cls()` with `-> Self` returned `type[C]`; an `Any` argument picked the first overload; union arguments to overloads were rejected; settable protocol attributes accepted read-only properties and covariant types; parameter defaults, `yield` values, `raise` operands, `del d[k]`, and assignments through `global`/`nonlocal` were not checked; `async def` bodies were not checked at all; `x in xs` did not narrow `Optional`; a walrus inside a comprehension was "not defined"; `(1,) + ("a",)` was rejected; a lambda, comprehension or walrus in a conditional-expression branch that narrowing ruled out crashed the checker. Earlier runs had found the `[misc]` code for tuple index out of range, `[typeddict-unknown-key]`, `[empty-body]` and unreachable overloads.
- **Soundness fuzzing** (`bench/fuzz.py`): a typed generator writes programs over `int`, `float`, `str`, `bool`, `list[int]`, `dict[str, int]`, `int | None`, `str | None`, `int | str` and `tuple[int, str]`, with functions, calls, comprehensions, `for` loops, `while` loops whose condition narrows, early `return` on `None` parameters, `isinstance` and `is not None` narrowing, a PEP 695 generic function, a `Protocol` implemented structurally by a small class hierarchy, and a higher-order function called with lambdas. Every expression is generated for a type, so the programs are well typed by construction. Over 200 seeds (18,939 lines): all 200 programs are accepted and none raises any exception, TypeError included, when run. Each of the 10,944 marked sites (annotated and plain assignments, arguments, returns) was then replaced in turn by a value of an incompatible type. A mutant only counts as rejected if Quoinstone reports, on the mutated line, the error code that the site's context checks (`assignment`, `arg-type` or `return-value`); an error of another kind counts as `wrong_error`. 10,843 mutants were rejected that way, 0 for the wrong reason, 101 were in code that Quoinstone had proved unreachable (no types recorded on the line, or a conditional-expression branch ruled out by narrowing; unreachable code is not checked, as in mypy), and none was missed. The test suite runs a 25-seed version of this.
- **Planted bugs** (`bench/planted_bugs.py`): five deliberate bugs are planted one at a time in a copy of the source, and the test suite must fail for each. All five are caught deterministically, each by a specific conformance file: narrowing not reset after an assignment, a branch join that drops a union member, a TypeVar bound that is ignored, a Protocol check that ignores method signatures, and overload resolution that picks the first match instead of the best.
- **Throughput**: 94 generated files, 50,141 lines, checked in 13.7 s (best of two runs, `python bench/perf.py --runs 2`), about 3,700 lines per second, single-threaded, including parsing. mypy and pyright are much faster on real code; this is a plain tree-walking implementation in Python.
- **Page**: 8 Playwright tests at 375 and 1,024 px with Verdana substituted for the design fonts: every example renders source, diagnostics and a painted CFG canvas with no sideways overflow; hovering and focusing names shows the narrowed type; the CFG stepper shows the state on entry and each edge's narrowing; diagnostics show codes and suggestions.

## Limitations

- **A subset, with small stubs.** The stubs cover the builtins the examples need plus `math`, `random` and `json`; anything else is `import-not-found`. Missing from the type system: `ParamSpec` and `Concatenate` (PEP 612 is not implemented), `TypeVarTuple`, `TypeGuard`/`TypeIs`, `NewType`, `NamedTuple`, `Enum`, non-total `TypedDict` and `NotRequired`, `Final` semantics, `ClassVar` semantics, `functools.partial`, decorators other than the built-in ones (a decorated function keeps its own signature), descriptors, metaclasses, `__getattr__`, coroutines (an `async def` body is checked, but calling it and `await` give `Any`), structural pattern matching (`match` bodies are checked but nothing is narrowed), and `*args`/`**kwargs` unpacking at call sites (arity is not checked when they appear).
- **Narrowing** applies to local names only, not to attributes (`self.x`) or subscripts. Narrowed types do not flow into lambdas or nested functions; they see the declared type. `try`/`finally` is approximated: handlers see the join of the states at the start and end of every block in the `try` body, and `return` inside `try` skips the `finally` block.
- **Variance** of user-defined generic classes is invariant (PEP 695 variance inference is not implemented); stub classes declare theirs.
- **Empty displays** without an expected type are `list[Any]`/`dict[Any, Any]` rather than mypy's partial types, so `x = []; x.append(1)` gives `list[Any]`, not `list[int]`.
- **Source files** are decoded as Python does (PEP 263 coding line, UTF-8 BOM); undecodable files and syntax errors are diagnostics. The checker runs on a thread with a 512 MB stack and a high recursion limit, so deeply nested expressions are checked; past that limit a file gets a single "nested too deeply" error.
- **Nested functions** are checked when their definition is reached in the outer function's first pass, so they can see an incomplete picture of the outer scope's inferred variables.
- **Hindley-Milner mode** covers only the fragment described in DESIGN.md: no numeric promotion inside it (`1 + 2.5` does not unify), lists only as homogeneous, no attributes, loops or containers other than lists and tuples. A function outside the fragment silently keeps `Any` parameters.
- **Speed**: about 3,700 lines per second. Fine for examples and small projects; slow for large code bases.
- **The page** shows recorded output. It does not run the checker in the browser (bundling Pyodide offline was out of scope), so you cannot edit the programs.

## License

MIT. See [LICENSE](LICENSE).
