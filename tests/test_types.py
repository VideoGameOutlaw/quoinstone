import ast

from quoinstone import cfg
from quoinstone.semanal import Program
from quoinstone.subtype import is_subtype, named, simplify_union, solve
from quoinstone.types import ANY, NEVER, LiteralType, TupleType, TypeVarType, UnionType, make_union

Program()  # loads the builtins stub and registers its classes
INT, FLOAT, STR, BOOL, OBJ, NONE = (named(n) for n in ("int", "float", "str", "bool", "object", "NoneType"))


def test_promotion_and_nominal() -> None:
    assert is_subtype(INT, FLOAT) and is_subtype(BOOL, INT) and is_subtype(INT, named("complex"))
    assert not is_subtype(FLOAT, INT) and not is_subtype(STR, INT)
    assert is_subtype(named("list", INT), named("Sequence", INT))
    assert is_subtype(named("list", INT), named("Iterable", FLOAT))  # covariant protocol
    assert not is_subtype(named("list", INT), named("list", FLOAT))  # invariant
    assert is_subtype(named("dict", STR, INT), named("Mapping", STR, OBJ))


def test_any_and_never() -> None:
    assert is_subtype(ANY, INT) and is_subtype(INT, ANY)
    assert is_subtype(NEVER, INT) and not is_subtype(INT, NEVER)
    assert is_subtype(INT, OBJ) and not is_subtype(OBJ, INT)


def test_unions_and_literals() -> None:
    u = make_union([INT, STR, INT])
    assert isinstance(u, UnionType) and len(u.items) == 2
    assert is_subtype(INT, u) and not is_subtype(u, INT)
    assert is_subtype(LiteralType(1, INT), INT) and not is_subtype(INT, LiteralType(1, INT))
    assert is_subtype(BOOL, make_union([LiteralType(True, BOOL), LiteralType(False, BOOL)]))
    assert str(simplify_union([BOOL, INT])) == "int"
    assert str(simplify_union([INT, STR, NONE])) == "int | str | None"
    assert str(simplify_union([LiteralType(True, BOOL), LiteralType(False, BOOL)])) == "bool"


def test_tuples() -> None:
    assert is_subtype(TupleType((INT, INT)), TupleType((), INT))
    assert not is_subtype(TupleType((), INT), TupleType((INT, INT)))
    assert is_subtype(TupleType((INT, STR)), named("Sequence", OBJ))


def test_solve_respects_bounds_and_constraints() -> None:
    bounded = TypeVarType("T", 900, FLOAT)
    env, bad = solve([bounded], {900: [(True, STR)]})
    assert bad and bad[0][1] == STR
    constrained = TypeVarType("N", 901, OBJ, (INT, STR))
    env, bad = solve([constrained], {901: [(True, BOOL)]})
    assert not bad and env[901] == INT


def test_cfg_splits_conditions() -> None:
    tree = ast.parse("if a and not b:\n    x = 1\nelse:\n    x = 2\n")
    g = cfg.build(tree.body)
    label = {b.id: b.label for b in g.blocks}
    edges = {(e.cond.id, e.positive): label[e.target] for b in g.blocks for e in b.succs if isinstance(e.cond, ast.Name)}
    assert edges[("a", False)].startswith("else") and edges[("a", True)] == "and"
    assert edges[("b", True)].startswith("else") and edges[("b", False)].startswith("if")


def test_cfg_while_true_has_no_false_edge() -> None:
    g = cfg.build(ast.parse("while True:\n    pass\n").body)
    assert all(not (e.cond is not None and not e.positive) for b in g.blocks for e in b.succs)
