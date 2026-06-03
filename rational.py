"""
rational.py — canonical identity AND canonical structure for rationals.

The first real bite of the "language problem": collapse encodings that are
*structurally different* but denote the same rational. A reduced fraction, an
unreduced fraction, two distinct continued fractions, and a Stern-Brocot path
for 13/19 all evaluate to one canonical node and one CID. The encoding carried
no meaning; the number is the meaning.

And the structure is canonical too. Every rational is the **mediant** of two
others in the Stern-Brocot tree, so a node's parent edges are *computed*, not
asserted by a human. "The hash is a mediant between two things": the rational a
CID addresses is the mediant of the rationals its two parents address, and that
betweenness is forced — recoverable from the number alone. So a rational node
carries its entire grounded ancestry (the mediant chain back to the 0/1, 1/0
roots) implicitly. For rationals, the whole graph — nodes, edges, derivation —
is mechanical. No name, no citation, no prose needed.
"""

from __future__ import annotations
from fractions import Fraction

from gnosis import cid

# Rationals are addressed by their canonical (reduced) form, so the node content
# is just that. Anything else (the encoding it arrived in, a human label) is not
# identity.


def node(frac: Fraction) -> dict:
    """Canonical node content for a rational — its reduced numerator/denominator."""
    return {"kind": "rational", "num": frac.numerator, "den": frac.denominator}


def rcid(frac: Fraction) -> str:
    return cid(node(frac))


# --- encodings, all of which evaluate down to the canonical Fraction ---


def from_fraction(num: int, den: int) -> Fraction:
    return Fraction(num, den)  # reduces automatically


def from_continued_fraction(quotients) -> Fraction:
    """Evaluate [a0; a1, a2, ...]. Note [..., n] and [..., n-1, 1] are equal —
    both collapse here, since we evaluate to the reduced Fraction."""
    f = Fraction(quotients[-1])
    for a in reversed(quotients[:-1]):
        f = a + 1 / f
    return f


def _mediant_t(a, b):
    """Mediant on (num, den) tuples, so the 1/0 (∞) boundary stays representable."""
    return (a[0] + b[0], a[1] + b[1])


def mediant(a: Fraction, b: Fraction) -> Fraction:
    return Fraction(a.numerator + b.numerator, a.denominator + b.denominator)


def from_stern_brocot_path(path: str) -> Fraction:
    """Evaluate an 'L'/'R' descent from the root via mediants."""
    lo, hi = (0, 1), (1, 0)  # 0/1 and 1/0 (∞)
    m = _mediant_t(lo, hi)
    for step in path:
        if step.upper() == "L":
            hi = m
        else:
            lo = m
        m = _mediant_t(lo, hi)
    return Fraction(m[0], m[1])


# --- the canonical structure: every rational is a mediant ---


def _descend(frac: Fraction):
    """Walk the Stern-Brocot tree to `frac`, yielding (move, lo, hi) tuples and
    ending with lo/hi being the two parents whose mediant is `frac`."""
    target = (frac.numerator, frac.denominator)
    lo, hi = (0, 1), (1, 0)
    path = []
    while True:
        m = _mediant_t(lo, hi)
        cmp = m[0] * target[1] - target[0] * m[1]  # sign of (m - target)
        if cmp == 0:
            return path, lo, hi
        if cmp > 0:  # m > target: target is to the left
            path.append("L")
            hi = m
        else:
            path.append("R")
            lo = m


def stern_brocot_path(frac: Fraction) -> str:
    return "".join(_descend(frac)[0])


def parents(frac: Fraction):
    """The two rationals whose mediant is `frac` — its canonical parent edges.
    Returned as (num, den) tuples so the ∞ boundary (1, 0) stays representable."""
    _, lo, hi = _descend(frac)
    return lo, hi


def ancestry(frac: Fraction):
    """The full mediant chain from the roots down to `frac` — the computed,
    name-free derivation of the rational. Each entry is the mediant at that depth."""
    chain = []
    lo, hi = (0, 1), (1, 0)
    target = (frac.numerator, frac.denominator)
    while True:
        m = _mediant_t(lo, hi)
        chain.append(Fraction(m[0], m[1]))
        cmp = m[0] * target[1] - target[0] * m[1]
        if cmp == 0:
            return chain
        if cmp > 0:
            hi = m
        else:
            lo = m
