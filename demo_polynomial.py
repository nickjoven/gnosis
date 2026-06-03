"""
Polynomials: dedup-by-meaning, and a canonicalizer verified by Schwartz-Zippel.

Run: python3 demo_polynomial.py
"""

import math
import random

import polynomial as P
from polynomial import var, const, add, mul, power, expr_to_poly, poly_cid, fingerprint

NV = 2  # variables x, y
x, y = var(0), var(1)

print("== dedup: many encodings of (x+1)^2 -> one node ==")
forms = {
    "pow((x+1),2)": power(add(x, const(1)), 2),
    "x^2+2x+1": add(power(x, 2), mul(const(2), x), const(1)),
    "(x+1)(x+1)": mul(add(x, const(1)), add(x, const(1))),
    "x^2+2x+2 (different)": add(power(x, 2), mul(const(2), x), const(2)),
}
cids = {}
for name, e in forms.items():
    c = poly_cid(expr_to_poly(e, NV))
    cids[name] = c
    base = cids["pow((x+1),2)"]
    print(f"  {name:22} {c[:12]}   equal: {c == base}")

print("\n== multivariate: (x+y)^2 vs x^2+2xy+y^2 -> one node ==")
a = poly_cid(expr_to_poly(power(add(x, y), 2), NV))
b = poly_cid(expr_to_poly(add(power(x, 2), mul(const(2), x, y), power(y, 2)), NV))
print(f"  equal: {a == b}")

print("\n== Schwartz-Zippel cross-audit: verify the canonicalizer by random evaluation ==")
e = power(add(x, const(1)), 2)
ok_correct, _, _ = P.certify(e, NV, expander=expr_to_poly, rng=random.Random(1))

def buggy_expander(expr, nvars, mul_pow=None):
    return expr_to_poly(expr, nvars, mul_pow=P.freshmans_dream_pow)

ok_buggy, cid_buggy, poly_buggy = P.certify(e, NV, expander=buggy_expander, rng=random.Random(1))
print(f"  correct expander certifies:                       {ok_correct}")
print(f"  buggy expander ((a+b)^2 -> a^2+b^2) certifies:    {ok_buggy}")

# show one disagreeing witness
pt = (12345, 0)
print(f"  witness at x=12345: expr(x+1)^2 = {P.expr_eval(e, pt)}   "
      f"buggy expansion = {P.poly_eval(poly_buggy, pt)}")

deg = expr_to_poly(e, NV).degree()
per_point = deg / P.PRIME
print(f"\n  soundness (Schwartz-Zippel): escape <= deg/p = {deg}/(2^61-1) "
      f"~ 2^{math.log2(per_point):.0f} per point")
print(f"  over k=16 points ~ 2^{16 * math.log2(per_point):.0f}  -> cryptographically negligible")
print("  the fingerprint IS a polynomial commitment; this soundness is Reed-Solomon /")
print("  SNARK / Freivalds soundness. A verified math identity and a commitment are one object.")

print("\n== the architecture transfers: address is BLAKE3 of canonical bytes ==")
fp = fingerprint(expr_to_poly(power(add(x, const(1)), 2), NV))
fp2 = fingerprint(expr_to_poly(add(power(x, 2), mul(const(2), x), const(1)), NV))
print(f"  same polynomial, two encodings -> same fingerprint: {fp == fp2}")
print("  pure map + canonical address => the same parallel/idempotent/deterministic ingest.")
