"""Held-out mechanical oracle for G2: canonical RationalPoly + Schwartz-Zippel."""

from __future__ import annotations

import random
import unittest
from fractions import Fraction

import polynomial as P
import test_polynomial


class OracleG2(unittest.TestCase):
    def test_baseline_passes(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_polynomial)
        res = unittest.TestResult()
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), f"baseline failed: {res.failures} {res.errors}")

    def test_sub_and_neg(self):
        x = P.Poly.var(1, 0)
        one = P.Poly.const(1, 1)
        z = (x + one) - (x + one)
        self.assertEqual(z.terms, {})
        self.assertEqual((-x + x).terms, {})

    def test_zero_denominator_raises(self):
        x = P.Poly.var(1, 0)
        zero = P.Poly.const(1, 0)
        with self.assertRaises(ZeroDivisionError):
            P.RationalPoly(x, zero)

    def test_sign_scalar_and_gcd_canonical_dedup(self):
        x = P.Poly.var(1, 0)
        c = lambda v: P.Poly.const(1, v)

        # (-2x - 2) / (-4) == (x + 1) / 2 == (x^2 - 1) / (2x - 2)
        r1 = P.RationalPoly(c(-2) * x - c(2), c(-4))
        r2 = P.RationalPoly(x + c(1), c(2))
        r3 = P.RationalPoly((x * x) - c(1), c(2) * x - c(2))
        self.assertEqual(P.rational_poly_cid(r1), P.rational_poly_cid(r2))
        self.assertEqual(P.rational_poly_cid(r2), P.rational_poly_cid(r3))

        # (x^2 + 3x + 2) / (x^2 - 1) == (x + 2) / (x - 1) == (-x - 2) / (1 - x)
        a = P.RationalPoly(x * x + c(3) * x + c(2), x * x - c(1))
        b = P.RationalPoly(x + c(2), x - c(1))
        d = P.RationalPoly(-(x + c(2)), c(1) - x)
        self.assertEqual(P.rational_poly_cid(a), P.rational_poly_cid(b))
        self.assertEqual(P.rational_poly_cid(b), P.rational_poly_cid(d))

        # Zero numerator always canonicalizes identically regardless of non-zero denominator
        z1 = P.RationalPoly(c(0), x + c(5))
        z2 = P.RationalPoly(c(0), c(-7) * x * x + c(3))
        self.assertEqual(P.rational_poly_cid(z1), P.rational_poly_cid(z2))

        # Distinct rationals must differ
        self.assertNotEqual(P.rational_poly_cid(r2), P.rational_poly_cid(b))

    def test_rational_eval_and_pole_handling(self):
        x = P.Poly.var(1, 0)
        c = lambda v: P.Poly.const(1, v)
        rp = P.RationalPoly(x + c(2), x - c(3))
        # Pole at x = 3 raises ZeroDivisionError
        with self.assertRaises(ZeroDivisionError):
            P.rational_poly_eval(rp, (3,))
        # At x = 5: 7 / 2 mod PRIME
        expected = 7 * pow(2, -1, P.PRIME) % P.PRIME
        self.assertEqual(P.rational_poly_eval(rp, (5,)), expected)

    def test_certify_rational_skips_poles_and_matches_schwartz_zippel(self):
        x = P.var(0)
        # (x^2 - 1) / (x - 1) has a removable pole at x = 1 in raw AST!
        num_e = P.add(P.power(x, 2), P.const(-1))
        den_e = P.add(x, P.const(-1))
        # Construct an RNG that intentionally proposes x = 1 first to verify pole resampling!
        class PoleFirstRng(random.Random):
            def __init__(self):
                super().__init__(12345)
                self._first = True

            def randrange(self, start, stop=None, step=1):
                if self._first:
                    self._first = False
                    return 1
                return super().randrange(start, stop, step)

        ok, rcid, rp = P.certify_rational(num_e, den_e, 1, k=16, rng=PoleFirstRng())
        self.assertTrue(ok)
        self.assertEqual(len(rcid), 64)
        # Canonical reduced form must equal (x + 1) / 1
        ref = P.RationalPoly(P.Poly.var(1, 0) + P.Poly.const(1, 1), P.Poly.const(1, 1))
        self.assertEqual(rcid, P.rational_poly_cid(ref))


if __name__ == "__main__":
    unittest.main()
