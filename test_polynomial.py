"""
Tests: canonical dedup, the Schwartz-Zippel cross-audit, and form<->invariant agreement.
"""

import random
import unittest

import polynomial as P
from polynomial import var, const, add, mul, power, expr_to_poly, poly_cid, fingerprint

NV = 2
x, y = var(0), var(1)


class TestPolynomial(unittest.TestCase):
    def test_encodings_dedup(self):
        a = poly_cid(expr_to_poly(power(add(x, const(1)), 2), NV))
        b = poly_cid(expr_to_poly(add(power(x, 2), mul(const(2), x), const(1)), NV))
        c = poly_cid(expr_to_poly(mul(add(x, const(1)), add(x, const(1))), NV))
        self.assertEqual(a, b)
        self.assertEqual(a, c)

    def test_distinct_polynomials_differ(self):
        a = poly_cid(expr_to_poly(power(add(x, const(1)), 2), NV))
        d = poly_cid(expr_to_poly(add(power(x, 2), mul(const(2), x), const(2)), NV))
        self.assertNotEqual(a, d)

    def test_multivariate_dedup(self):
        a = poly_cid(expr_to_poly(power(add(x, y), 2), NV))
        b = poly_cid(expr_to_poly(add(power(x, 2), mul(const(2), x, y), power(y, 2)), NV))
        self.assertEqual(a, b)

    def test_fingerprint_is_invariant_over_encoding(self):
        a = fingerprint(expr_to_poly(power(add(x, const(1)), 2), NV))
        b = fingerprint(expr_to_poly(mul(add(x, const(1)), add(x, const(1))), NV))
        self.assertEqual(a, b)

    def test_schwartz_zippel_certifies_correct_expander(self):
        e = power(add(x, mul(const(3), y), const(1)), 3)
        ok, _, _ = P.certify(e, NV, rng=random.Random(7))
        self.assertTrue(ok)

    def test_schwartz_zippel_catches_buggy_expander(self):
        def buggy(expr, nvars, mul_pow=None):
            return expr_to_poly(expr, nvars, mul_pow=P.freshmans_dream_pow)
        e = power(add(x, const(1)), 2)
        ok, _, _ = P.certify(e, NV, expander=buggy, rng=random.Random(7))
        self.assertFalse(ok)

    def test_form_and_invariant_agree_on_value(self):
        # the canonical form, evaluated, equals the expression evaluated directly
        e = mul(add(x, const(2)), add(x, const(-2)))  # x^2 - 4
        Poly = expr_to_poly(e, NV)
        rng = random.Random(3)
        for _ in range(20):
            pt = (rng.randrange(1, P.PRIME), rng.randrange(1, P.PRIME))
            self.assertEqual(P.expr_eval(e, pt), P.poly_eval(Poly, pt))

    def test_known_evaluation(self):
        e = add(power(x, 2), const(1))   # x^2 + 1
        self.assertEqual(P.poly_eval(expr_to_poly(e, NV), (10, 0)), 101)


if __name__ == "__main__":
    unittest.main()
