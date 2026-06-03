"""
boolean.py — ROBDD: a true canonical form for boolean functions.

A Reduced Ordered Binary Decision Diagram is THE canonical form: under a fixed
variable order, every boolean function has a unique ROBDD, so two formulas are
equivalent iff their ROBDDs are identical. (a&b)|(a&c) and a&(b|c) -> one CID.

The pretty part: an ROBDD node's identity is (var, low, high), and reduction is
exactly (1) merge isomorphic subgraphs, (2) drop nodes with low==high. Hash-cons
those on gnosis.cid and the reduction rules fall out for free — **the ROBDD's
unique table is a content-addressed store.** The CAS reappears *inside* the
canonical form.

Invariant: the truth table, by direct evaluation of the formula — independent of
the BDD construction. The cross-audit (walk the BDD vs evaluate the formula)
catches a buggy reducer. For n variables the truth table is the *complete*
invariant, so two functions collide iff they are genuinely equal.

Issue it also solves: combinational circuit equivalence checking (EDA / hardware
verification) is exactly "do these two formulas share an ROBDD?"
"""

from __future__ import annotations
from gnosis import cid


def var(i):
    return ("var", i)


def const(b):
    return ("const", int(bool(b)))


def NOT(a):
    return ("not", a)


def AND(*es):
    out = es[0]
    for e in es[1:]:
        out = ("and", out, e)
    return out


def OR(*es):
    out = es[0]
    for e in es[1:]:
        out = ("or", out, e)
    return out


def XOR(a, b):
    return ("xor", a, b)


def eval_bool(e, assign):
    op = e[0]
    if op == "var":
        return assign[e[1]]
    if op == "const":
        return e[1]
    if op == "not":
        return 1 - eval_bool(e[1], assign)
    if op == "and":
        return eval_bool(e[1], assign) & eval_bool(e[2], assign)
    if op == "or":
        return eval_bool(e[1], assign) | eval_bool(e[2], assign)
    if op == "xor":
        return eval_bool(e[1], assign) ^ eval_bool(e[2], assign)
    raise ValueError(f"bad expr {e!r}")


def truth_table(e, nvars):
    """The complete invariant, by direct evaluation of the formula."""
    rows = []
    for bits in range(1 << nvars):
        assign = {i: (bits >> i) & 1 for i in range(nvars)}
        rows.append(eval_bool(e, assign))
    return tuple(rows)


class BDD:
    def __init__(self, nvars, order=None):
        self.nvars = nvars
        self.order = order if order is not None else list(range(nvars))
        self.nodes: dict[str, tuple] = {}  # cid -> (var, lo, hi); the unique table
        self.T0 = cid(("bdd_terminal", 0))
        self.T1 = cid(("bdd_terminal", 1))

    def _term(self, b):
        return self.T1 if b else self.T0

    def _node(self, v, lo, hi):
        if lo == hi:                       # redundant-node elimination
            return lo
        c = cid(("bdd_node", v, lo, hi))   # hash-cons: isomorphic merge for free
        self.nodes[c] = (v, lo, hi)
        return c

    def build(self, e):
        return self._build(e, {})

    def _build(self, e, assign):
        if len(assign) == self.nvars:
            return self._term(eval_bool(e, assign))
        v = self.order[len(assign)]
        lo = self._build(e, {**assign, v: 0})
        hi = self._build(e, {**assign, v: 1})
        return self._node(v, lo, hi)

    def evaluate(self, root, assign):
        c = root
        while c in self.nodes:
            v, lo, hi = self.nodes[c]
            c = hi if assign[v] else lo
        return 1 if c == self.T1 else 0

    def bdd_truth_table(self, root):
        rows = []
        for bits in range(1 << self.nvars):
            assign = {i: (bits >> i) & 1 for i in range(self.nvars)}
            rows.append(self.evaluate(root, assign))
        return tuple(rows)

    def size(self, root):
        seen, stack = set(), [root]
        while stack:
            c = stack.pop()
            if c in self.nodes and c not in seen:
                seen.add(c)
                _, lo, hi = self.nodes[c]
                stack.extend((lo, hi))
        return len(seen)


class BuggyBDD(BDD):
    """A deliberately broken builder that swaps the cofactor branches."""
    def _build(self, e, assign):
        if len(assign) == self.nvars:
            return self._term(eval_bool(e, assign))
        v = self.order[len(assign)]
        lo = self._build(e, {**assign, v: 0})
        hi = self._build(e, {**assign, v: 1})
        return self._node(v, hi, lo)  # BUG: branches swapped


def bool_cid(e, nvars, order=None):
    """Canonical content-address of a boolean function — its ROBDD root."""
    return BDD(nvars, order).build(e)


def certify(e, nvars, builder=BDD, order=None):
    """Cross-audit: the canonical ROBDD, walked, must reproduce the formula's
    truth table. Returns (ok, root_cid)."""
    b = builder(nvars, order)
    root = b.build(e)
    return b.bdd_truth_table(root) == truth_table(e, nvars), root
