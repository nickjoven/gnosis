"""
polynomial.py — the strongest confirming domain for the gnosis architecture.

A polynomial has a canonical form (expand + collect + sort), so many encodings
collapse to one address: (x+1)^2, x^2+2x+1, (x+1)(x+1) -> one CID. That confirms
dedup-by-meaning.

But the real point is the *invariant*, and why it confirms the architecture
where rationals only gestured at it. The invariant is **evaluation at random
points** (Schwartz-Zippel), computed by a route — Horner on the expression tree
— that shares NO machinery with expansion. So a canonicalizer bug cannot fool
it, and the form<->invariant cross-audit becomes a *theorem*:

    Two degree-d polynomials that differ agree at a uniformly random point with
    probability <= d / |field|.  (Schwartz-Zippel)

Over the Mersenne prime field p = 2^61 - 1, that is ~2^-60 per point; over k
points, ~(d/p)^k. The cross-audit's escape probability is therefore
cryptographically negligible. This is not an analogy: the fingerprint is a
**polynomial commitment**, and this soundness is the soundness under Reed-Solomon
codes, polynomial-IOP SNARKs, and Freivalds' matrix-product check. A mathematical
identity verified by random evaluation and a cryptographic commitment are the
same object.

Addressing reuses gnosis.cid (BLAKE3 of canonical bytes), so the parallel /
idempotent / deterministic properties transfer unchanged.
"""

from __future__ import annotations
import random
from fractions import Fraction

from gnosis import cid

PRIME = (1 << 61) - 1  # Mersenne prime; exact in Python big-ints


# --- canonical form: a multivariate polynomial as {monomial: coeff} ---


class Poly:
    __slots__ = ("nvars", "terms")

    def __init__(self, nvars, terms):
        self.nvars = nvars
        self.terms = {m: Fraction(c) for m, c in terms.items() if Fraction(c) != 0}

    @staticmethod
    def const(nvars, c):
        c = Fraction(c)
        return Poly(nvars, {tuple([0] * nvars): c} if c != 0 else {})

    @staticmethod
    def var(nvars, i):
        m = [0] * nvars
        m[i] = 1
        return Poly(nvars, {tuple(m): Fraction(1)})

    def __add__(self, o):
        t = dict(self.terms)
        for m, c in o.terms.items():
            t[m] = t.get(m, Fraction(0)) + c
        return Poly(self.nvars, t)

    def __mul__(self, o):
        t: dict = {}
        for m1, c1 in self.terms.items():
            for m2, c2 in o.terms.items():
                m = tuple(a + b for a, b in zip(m1, m2))
                t[m] = t.get(m, Fraction(0)) + c1 * c2
        return Poly(self.nvars, t)

    def __pow__(self, n):
        r = Poly.const(self.nvars, 1)
        for _ in range(n):
            r = r * self
        return r

    def degree(self):
        return max((sum(m) for m in self.terms), default=0)

    def canonical(self):
        """Deterministic, sorted (monomial, [num, den]) list — the address payload."""
        return [(list(m), [c.numerator, c.denominator]) for m, c in sorted(self.terms.items())]


def poly_cid(P: Poly) -> str:
    return cid({"kind": "polynomial", "nvars": P.nvars, "terms": P.canonical()})


# --- expressions: an AST that expands to a Poly OR evaluates directly ---
# The two routes are independent: the cross-audit checks expand-then-eval against
# eval-directly. ("var", i) | ("const", Fraction) | ("add"|"mul", a, b) | ("pow", e, n)


def var(i):
    return ("var", i)


def const(c):
    return ("const", Fraction(c))


def add(*es):
    out = es[0]
    for e in es[1:]:
        out = ("add", out, e)
    return out


def mul(*es):
    out = es[0]
    for e in es[1:]:
        out = ("mul", out, e)
    return out


def power(e, n):
    return ("pow", e, n)


def expr_to_poly(e, nvars, mul_pow=None):
    """Expand an expression to its canonical Poly (the canonicalizer)."""
    op = e[0]
    if op == "var":
        return Poly.var(nvars, e[1])
    if op == "const":
        return Poly.const(nvars, e[1])
    if op == "add":
        return expr_to_poly(e[1], nvars, mul_pow) + expr_to_poly(e[2], nvars, mul_pow)
    if op == "mul":
        return expr_to_poly(e[1], nvars, mul_pow) * expr_to_poly(e[2], nvars, mul_pow)
    if op == "pow":
        if mul_pow is not None:
            return mul_pow(expr_to_poly(e[1], nvars, mul_pow), e[2], nvars)
        return expr_to_poly(e[1], nvars, mul_pow) ** e[2]
    raise ValueError(f"bad expr {e!r}")


def _coeff_mod(c: Fraction, p=PRIME) -> int:
    return c.numerator % p * pow(c.denominator % p, -1, p) % p


def expr_eval(e, point, p=PRIME):
    """Evaluate the expression directly at a point in GF(p) — Horner, no expansion."""
    op = e[0]
    if op == "var":
        return point[e[1]] % p
    if op == "const":
        return _coeff_mod(e[1], p)
    if op == "add":
        return (expr_eval(e[1], point, p) + expr_eval(e[2], point, p)) % p
    if op == "mul":
        return expr_eval(e[1], point, p) * expr_eval(e[2], point, p) % p
    if op == "pow":
        return pow(expr_eval(e[1], point, p), e[2], p)
    raise ValueError(f"bad expr {e!r}")


def poly_eval(P: Poly, point, p=PRIME):
    total = 0
    for m, c in P.terms.items():
        term = _coeff_mod(c, p)
        for xi, exp in zip(point, m):
            term = term * pow(xi % p, exp, p) % p
        total = (total + term) % p
    return total


# Fixed points -> a stable fingerprint (the invariant used for dedup/global audit).
def _fixed_points(nvars, k, seed=0xC0FFEE):
    rng = random.Random(seed)
    return [tuple(rng.randrange(1, PRIME) for _ in range(nvars)) for _ in range(k)]


def fingerprint(P: Poly, k=4):
    """A polynomial commitment: evaluations at k fixed points in GF(p)."""
    return tuple(poly_eval(P, pt) for pt in _fixed_points(P.nvars, k))


def certify(e, nvars, expander=expr_to_poly, k=16, rng=None):
    """Schwartz-Zippel cross-audit: the expanded canonical form must agree with
    the expression's direct evaluation at k *random* points. A correct expander
    always certifies; a buggy one is caught with escape probability <=
    (deg/PRIME)^k. Returns (ok, form_cid, P)."""
    P = expander(e, nvars)
    rng = rng or random.Random()
    pts = [tuple(rng.randrange(1, PRIME) for _ in range(nvars)) for _ in range(k)]
    ok = all(expr_eval(e, pt) == poly_eval(P, pt) for pt in pts)
    return ok, poly_cid(P), P


def freshmans_dream_pow(P: Poly, n, nvars):
    """A DELIBERATELY BUGGY squaring: (sum t_i)^n -> sum t_i^n, dropping every
    cross term. Used to show the cross-audit catch it. (a+b)^2 -> a^2+b^2."""
    t: dict = {}
    for m, c in P.terms.items():
        mm = tuple(x * n for x in m)
        t[mm] = t.get(mm, Fraction(0)) + c ** n
    return Poly(nvars, t)
