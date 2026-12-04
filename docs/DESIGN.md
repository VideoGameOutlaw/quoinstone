# Quoinstone design

This document states the typing rules Quoinstone implements, the narrowing algorithm, and the
Hindley-Milner fragment. References: PEP 484 (type hints), PEP 544 (protocols), PEP 586 (literal
types), PEP 589 (TypedDict), PEP 612 (parameter specification variables, which Quoinstone does
*not* implement), PEP 695 (type parameter syntax), and Benjamin C. Pierce, *Types and Programming
Languages* (MIT Press, 2002), chapters 15 (subtyping), 16 (metatheory of subtyping), 22 (type
reconstruction) and 23 (universal types).

## 1. Types

| Form | Representation |
|---|---|
| `C[A, ...]` for a class | `Instance(info, args)`; `None` is `Instance(NoneType)` |
| `Literal[v]` | `LiteralType(v, fallback)`; `bool` literals are distinct from `int` literals |
| `tuple[A, B]`, `tuple[A, ...]` | `TupleType(items)` / `TupleType((), variadic=A)` |
| `Callable[[A], R]`, a `def` | `CallableType(params, ret, type_vars)`; parameters carry a kind (positional, optional, `*args`, keyword-only, `**kwargs`) |
| overloads | `Overloaded(items)` |
| `A \| B` | `UnionType`, always flattened, deduplicated, without `Never` |
| `T` | `TypeVarType(id, upper_bound, values, variance)` |
| TypedDict | `TypedDictType(name, items, fallback=Mapping[str, object])` |
| `type[C]`, a class object | `TypeType(C)` |
| `Any`, `Never` | `AnyType`, `NeverType` |

## 2. Subtyping (`subtype.py`)

`S <: T` is decided structurally on these forms, following TAPL chapter 15 with Python's additions:

- `Any` is compatible in both directions (it is not a top or bottom type but an escape, PEP 484). `Never <: T` for every `T`. `T <: object` for every `T`.
- Unions: `A | B <: T` iff `A <: T` and `B <: T`; `S <: A | B` iff `S <: A` or `S <: B`. `bool <: Literal[True] | Literal[False]`.
- Literals: `Literal[v] <: Literal[w]` iff the values and their types are equal; `Literal[v] <: T` iff `fallback(v) <: T` (PEP 586).
- Nominal classes: `C[A] <: D[B]` iff `D` is in the MRO of `C`, and after mapping `C[A]` up to `D` (substituting through the declared bases) each argument pair is related by `D`'s declared variance: covariant `a <: b`, contravariant `b <: a`, invariant both. The numeric tower of PEP 484 is a separate promotion rule: `int <: float <: complex` and `bool` with them.
- Protocols (PEP 544): `S <: P[A]` iff every member of `P` (from every protocol class in its MRO) exists on `S` and the member type of `S`, bound to `S`, is a subtype of the member type of `P[A]`, bound to `P[A]`. A plain attribute member of `P` is settable through the protocol, so it must also be settable on `S` (not a property without a setter or a frozen dataclass field) and its type is invariant. Recursive protocol checks assume the pair being checked (coinductively).
- Callables: contravariant in parameters, covariant in the return (TAPL 15.2). Positional parameter `i` of the supertype must be accepted by parameter `i` (or `*args`) of the subtype; extra subtype parameters must be optional; keyword-only parameters match by name or `**kwargs`. A generic subtype is first instantiated against the supertype.
- Tuples are covariant per position; a fixed tuple is a subtype of a variadic one when all items are; tuples are also instances of `tuple[join(items)]` for nominal checks.
- TypedDict (PEP 589): `S <: T` iff every key of `T` is in `S` with a mutually compatible (invariant) value type; extra keys are allowed in `S`.

## 3. Joins

Where control flow meets, a variable's type is the union of its incoming types, simplified by
dropping members that another member nominally contains (`bool` into `int`, `Literal[1]` into
`int`) and turning `Literal[True] | Literal[False]` into `bool`. Promotion is not used for this
simplification, so `int | float` stays as written and `isinstance` can still separate the two.
Element types of displays and solved type variables use a promoting join instead (`[1, 2.5]` is
`list[float]`), which is mypy's behaviour.

## 4. Declared and current types

Every local has a *declared* type: its annotation, or the widened type of its first assignment in
reverse postorder (so `x = 1` declares `int`). `x = None` followed by another assignment declares
`Optional[...]` of the other type. Assignments are checked against the declared type. The *current*
type is the declared type refined by flow: assigning to a variable declared with a union type sets
its current type to the assigned type (widened unless the declaration contains literals); other
declarations keep the declared type as the current type. This is the rule that resets narrowing
after `x = y`.

## 5. Narrowing algorithm

Each function body becomes a control-flow graph (`cfg.py`) of basic blocks. A condition is
decomposed recursively:

```
cond(a and b, T, F) = cond(a, B, F); cond(b, T, F)     with B a new block
cond(a or b,  T, F) = cond(a, T, B); cond(b, T, F)
cond(not a,   T, F) = cond(a, F, T)
cond(atom,    T, F) = block tests atom; edge (atom, true) to T; edge (atom, false) to F
```

so every edge carries at most one atomic test and a polarity. Constant tests (`while True`) drop
the impossible edge.

The analysis is a forward dataflow problem over the lattice of maps from names to types, ordered
pointwise by subtyping, with "unreachable" as bottom. The transfer function of a block runs its
statements; the transfer function of an edge applies `narrow(state, atom, polarity)`:

| atom | positive | negative |
|---|---|---|
| `isinstance(x, C)` | members of `x` that are subtypes of `C`, and `C` for members `C` subclasses (`Any` becomes `C`) | members that are not subtypes of `C` |
| `x is None` | `None` (and `None` out of `object` or `Any`) | members other than `None` |
| `x == lit` | literal members equal to `lit`; non-literal members unchanged | literal members not equal to `lit` |
| `x` | members that can be truthy (`None`, falsy literals and empty tuples removed, `bool` to `Literal[True]`) | members that can be falsy (instances without `__bool__`/`__len__` removed) |
| `callable(x)` | callable members | non-callable members |

If narrowing leaves `Never`, the edge is unreachable. States meet by the join of section 3.
Exception edges carry the join of a block's entry and exit states. A call to a function returning
`Never` makes the rest of its block unreachable.

Solving: if the graph is acyclic, one pass in reverse postorder computes every entry state before
it is needed and reports at the same time. Otherwise a worklist iterates in reverse-postorder
priority without reporting; after 12 visits to a block, incoming states are widened to declared
types, which bounds the iteration because each name's current type is then fixed. A final pass
reports diagnostics and records the type of every name occurrence, using the converged entry
states. Blocks whose entry state is unreachable are skipped. Conditional expressions, `and` and
`or` inside expressions use the same `narrow` function on a temporary state.

## 6. Generic calls

For a call to a generic callable `f`, the type variables are renamed apart, then:

1. The expected type of the call gives upper bounds: `ret(f) <: expected`.
2. Each argument that is not a lambda is checked (with the parameter type as context when it has
   no unsolved variables) and gives lower bounds `arg <: param`. Constraint collection descends
   through classes by mapping the argument's class to the parameter's class and following the
   declared variance (invariant positions give both bounds), into tuples, callables (parameters
   reversed), unions (matching members by class) and protocols (member by member).
3. Lambdas are checked against the parameter type with the variables solved so far, then add
   their own constraints.
4. Each variable is solved: an upper bound from context wins; otherwise the promoting join of the
   lower bounds, widened unless a literal is expected; otherwise `Any`. A bound must then hold
   (`[type-var]` otherwise). A constrained variable takes the first constraint the solution fits
   (so `bool` becomes `int` for `TypeVar("N", int, str)`).
5. Arguments are checked against the substituted parameters.

Inside a generic function, a type variable is rigid: it is only a subtype of itself and of its
bound. A body using a constrained variable is checked once per constraint, as in mypy.

Overloads are resolved by trying every item without reporting. Of the items that accept the
arguments, the one whose parameter types are pairwise subtypes of every other match is chosen;
if none dominates, the first match is chosen. An item that an earlier item makes unreachable is
reported as `[overload-cannot-match]`.

Three refinements follow mypy. If the return type is a bare type variable, the expected type is not
used to solve it (it would only move the error from the assignment to an argument). Overload items
are matched on the arguments; only if none matches with the expected type is matching retried
without it. If no item matches and an argument is a union, each member is tried on its own (union
math), and the call succeeds with the join of the results when every member matches some item.
When an argument is `Any` and several items match with different return types, the result is `Any`.

Inside a method whose signature mentions `Self`, `Self` is a rigid type variable bounded by the
class, and an unannotated `self` (or `cls`, as `type[Self]`) has that type, so `return Shape()`
where `Self` is promised is an error: a subclass may be the receiver.

## 7. Return type inference

A function with annotated or unannotated parameters and no return annotation gets the join of its
`return` expression types (widened), plus `None` if its end is reachable, or `Never` if neither.
Callers trigger the check lazily and the result is memoised. A recursive call made while the
function is being inferred has type `Never`, the identity of the join, so `def f(n): ... return n *
f(n - 1)` infers `int` from the base case. Generator functions infer `Generator[Y, None, None]`;
in a generator annotated `Iterator[Y]`, `Iterable[Y]` or `Generator[Y, ...]` each `yield` (and
each element of a `yield from`) is checked against `Y`.

The body of an `async def` is checked against its declared return type, but coroutines are not
modelled: a call to an `async def` has type `Any`, and so does `await`.

## 8. The Hindley-Milner fragment (`--hm`)

For fully unannotated top-level functions, `hm.py` runs Algorithm W (Damas and Milner; TAPL
chapter 22 for constraint-based reconstruction and section 22.7 for let-polymorphism) before the
normal checker.

Monotypes: type variables, `int`, `float`, `str`, `bool`, `None`, `list[t]`, `tuple[t, ...]`
(fixed length) and functions `t1 -> ... -> tn -> r`.

Expressions in the fragment: names, int/float/str/bool/None constants, `+ - * / // %`, unary
`-`/`+`/`not`, a single comparison, `and`/`or` (both operands and the result unify), conditional
expressions, calls with positional arguments, lambdas, tuples, list displays (homogeneous) and list
indexing with an `int`. Statements: `return`, single-name assignment, `if`/`else`, expression
statements and `pass`. Names resolve to parameters, local let-bindings, earlier HM-inferred
functions, a few builtins (`len : list[a] -> int`, `str : a -> str`, `abs : a -> a` with `a` in
{int, float}) and annotated module functions whose signatures use only the monotypes above.

Operators carry constraint sets, a restricted form of qualified types: `+` is `a -> a -> a` with
`a` in {int, float, str}; `- * // %` restrict `a` to {int, float}; `/` returns `float`; ordering
comparisons need {int, float, str}; `==` only unifies. Unifying two variables intersects their sets;
binding a variable to a type checks membership. There is no numeric promotion inside the fragment,
so `1 + 2.5` fails to unify.

Let-polymorphism: a local assignment generalises over the variables not free in the environment,
so `i = lambda z: z` can be used at `int` and at `str` in the same function. Recursion is
monomorphic. A top-level function generalises over all its free variables; a variable with a
constraint set becomes a constrained `TypeVar`, so `def add(a, b): return a + b` gets
`def [T1] (a: T1, b: T1) -> T1` with `T1` constrained to (int, float, str). The normal checker then checks the body once
per constraint, which re-validates the inferred signature independently, and checks call sites
with the usual generic-call rules.

A function outside the fragment, or one that fails to unify, is left alone: its parameters are
`Any` and its return type is inferred as in section 7.

## 9. What is deliberately different from mypy

- Return types of partly or fully unannotated functions are inferred (mypy treats them as `Any`).
- Empty displays without context are `list[Any]`, not partial types.
- Overload resolution picks the most specific match rather than relying on declaration order
  (and reports orders where that would matter).
- Narrowed types are not carried into nested functions and lambdas; they see the declared type
  (mypy keeps the narrowing when the variable is not assigned after the nested definition).
