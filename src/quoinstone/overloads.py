"""Overload resolution: matching items, union math and ``Any`` arguments, the most specific match."""

from __future__ import annotations

import ast

from . import subtype
from .base import Arg, CheckerBase, q
from .subtype import is_subtype
from .types import ANY, AnyType, CallableType, Overloaded, Type, UnionType, items_of, make_union


class OverloadChecker(CheckerBase):
    def call_overloaded(self, o: Overloaded, args: list[Arg], node: ast.AST,
                        expected: Type | None) -> Type:
        matches = self.overload_matches(o, args, node, expected)
        if not matches and expected is not None:
            # Like mypy, items are matched on the arguments; the context only refines the chosen one.
            matches = self.overload_matches(o, args, node, None)
            if matches:
                expected = None
        if not matches:
            split = self.union_math(o, args, node, expected)
            if split is not None:
                return split
        if not matches:
            self.quiet += 1
            try:
                shown = ", ".join(q(self.arg_type(a, None)) for a in args)
            finally:
                self.quiet -= 1
            name = o.items[0].name or "function"
            self.err(node, "call-overload", f'No overload variant of "{name}" matches argument types {shown}',
                     "possible overloads: " + "; ".join(str(i) for i in o.items))
            for a in args:
                self.arg_type(a, None)
            return ANY
        best = self.best_overload(matches)
        ambiguous = len(matches) > 1 and self.any_argument(args)
        ret, _ = self.call_callable(best, args, node, expected)
        if ambiguous:
            # An Any argument can match several items: the result is only known if they all agree (as in mypy).
            self.quiet += 1
            before = self.quiet_errors
            try:
                rets = [self.call_callable(m, args, node, expected)[0] for m in matches]
            finally:
                self.quiet -= 1
                self.quiet_errors = before
            if not all(subtype.is_equivalent(r, rets[0]) for r in rets):
                return ANY
        return ret

    def overload_matches(self, o: Overloaded, args: list[Arg], node: ast.AST, expected: Type | None) -> list[CallableType]:
        matches: list[CallableType] = []
        for item in o.items:
            self.quiet += 1
            before = self.quiet_errors
            try:
                _, errs = self.call_callable(item, args, node, expected)
            finally:
                self.quiet -= 1
                self.quiet_errors = before
            if errs == 0:
                matches.append(item)
        return matches

    def union_math(self, o: Overloaded, args: list[Arg], node: ast.AST, expected: Type | None) -> Type | None:
        """An argument of union type matches when each member matches some item; the results are joined."""
        self.quiet += 1
        before = self.quiet_errors
        try:
            types = [self.arg_type(a, None) if a.star == 0 else None for a in args]
            at = next((i for i, t in enumerate(types) if isinstance(t, UnionType)), None)
            split = types[at] if at is not None else None
            if at is None or split is None:
                return None
            outs: list[Type] = []
            for member in items_of(split):
                trial = list(args)
                trial[at] = Arg(None, member, args[at].name)
                found = self.overload_matches(o, trial, node, None)
                if found:
                    outs.append(self.call_callable(self.best_overload(found), trial, node, None)[0])
                    continue
                sub = self.union_math(o, trial, node, None)  # another union argument further right
                if sub is None:
                    return None
                outs.append(sub)
        finally:
            self.quiet -= 1
            self.quiet_errors = before
        for a in args:  # check and record the arguments once, for real
            self.arg_type(a, None)
        return make_union(outs)

    def any_argument(self, args: list[Arg]) -> bool:
        self.quiet += 1
        before = self.quiet_errors
        try:
            return any(isinstance(self.arg_type(a, None), AnyType) for a in args)
        finally:
            self.quiet -= 1
            self.quiet_errors = before

    def best_overload(self, matches: list[CallableType]) -> CallableType:
        """The matching candidate whose parameters are at least as specific as every other match."""
        for cand in matches:
            if all(other is cand or _more_specific(cand, other) for other in matches):
                return cand
        return matches[0]


def _more_specific(a: CallableType, b: CallableType) -> bool:
    for pa, pb in zip(a.params, b.params, strict=False):
        if not is_subtype(pa.type, pb.type):
            return False
    return True
